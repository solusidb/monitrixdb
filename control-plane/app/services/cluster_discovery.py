"""
Cluster Discovery Service
Handles discovery of existing database clusters via SSH or connection string
"""
import logging
from typing import Dict, Any, List, Optional
from urllib.parse import urlparse

# Try to import paramiko, but make it optional
try:
    import paramiko
    PARAMIKO_AVAILABLE = True
except ImportError:
    PARAMIKO_AVAILABLE = False
    paramiko = None

# Try to import psycopg, but make it optional
try:
    import psycopg
    from psycopg.rows import dict_row
    PSYCOPG_AVAILABLE = True
except ImportError:
    PSYCOPG_AVAILABLE = False
    psycopg = None

logger = logging.getLogger(__name__)


class ClusterDiscoveryService:
    """Service for discovering existing database clusters"""
    
    @staticmethod
    def discover_via_connection(
        connection_string: str,
        cloud_provider: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Discover cluster information via connection string (cloud-managed databases).
        
        Args:
            connection_string: Database connection string
            cloud_provider: Cloud provider name (gcp, aws, azure)
        
        Returns:
            Dictionary containing discovered cluster information
        """
        if not PSYCOPG_AVAILABLE:
            raise ValueError("psycopg is required for connection-based discovery. Please install: pip install psycopg[binary]")
        
        parsed = urlparse(connection_string)
        
        # Extract connection details
        host = parsed.hostname
        port = parsed.port or 5432
        database = parsed.path.lstrip('/') or 'postgres'
        user = parsed.username or 'postgres'
        password = parsed.password
        
        # Build connection dict
        conn_params = {
            'host': host,
            'port': port,
            'dbname': database,
            'user': user,
        }
        if password:
            conn_params['password'] = password
        
        try:
            # Connect and discover
            with psycopg.connect(**conn_params) as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    # Get PostgreSQL version
                    cur.execute("SELECT version();")
                    version_row = cur.fetchone()
                    version_str = version_row['version'] if version_row else "Unknown"
                    
                    # Extract version number (e.g., "PostgreSQL 14.9" -> "14.9")
                    import re
                    version_match = re.search(r'PostgreSQL (\d+\.\d+)', version_str)
                    version = version_match.group(1) if version_match else "14"
                    
                    # Get databases
                    cur.execute("""
                        SELECT datname 
                        FROM pg_database 
                        WHERE datistemplate = false
                        ORDER BY datname
                    """)
                    databases = [row['datname'] for row in cur.fetchall()]
                    
                    # Get users/roles
                    cur.execute("""
                        SELECT rolname 
                        FROM pg_roles 
                        WHERE rolcanlogin = true
                        ORDER BY rolname
                    """)
                    users = [row['rolname'] for row in cur.fetchall()]
                    
                    # Get extensions
                    cur.execute("""
                        SELECT extname, extversion
                        FROM pg_extension
                        ORDER BY extname
                    """)
                    extensions = [
                        {"name": row['extname'], "version": row['extversion']}
                        for row in cur.fetchall()
                    ]
                    
                    # Check if this is a replica
                    cur.execute("SELECT pg_is_in_recovery();")
                    row = cur.fetchone()
                    is_replica = row['pg_is_in_recovery'] if row else False
                    
                    # Get replication info if primary
                    replication_info = {}
                    if not is_replica:
                        cur.execute("""
                            SELECT count(*) as replica_count
                            FROM pg_stat_replication
                        """)
                        rep_row = cur.fetchone()
                        replication_info = {
                            "type": "streaming_replication",
                            "synchronous": False,
                            "replicas": rep_row['replica_count'] if rep_row else 0
                        }
        
        except Exception as e:
            logger.error(f"Error discovering cluster via connection: {e}", exc_info=True)
            raise ValueError(f"Failed to connect to database: {str(e)}")
        
        return {
            "cluster_type": "cloud_managed",
            "engine": "postgresql",
            "version": version,
            "cloud_provider": cloud_provider,
            "primary_node": {
                "hostname": host,
                "port": port,
            },
            "nodes": [{
                "hostname": host,
                "ip": host,  # For cloud, hostname might be the IP
                "port": port,
                "role": "replica" if is_replica else "primary",
            }],
            "databases": databases,
            "users": users,
            "extensions": extensions,
            "replication": replication_info,
            "warnings": [
                "Cloud-managed database detected. Some management features may be limited.",
                "Monitoring will be query-based. Consider enabling cloud API integration for better metrics."
            ],
            "recommendations": [
                "Ensure connection string credentials are stored securely",
                "Consider setting up automated backups via cloud provider",
            ]
        }
    
    @staticmethod
    def discover_via_ssh(
        nodes: List[Dict[str, str]],
        ssh_config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Discover cluster information via SSH (self-managed clusters).
        
        Args:
            nodes: List of node dictionaries with 'ip' and/or 'hostname'
            ssh_config: SSH configuration dictionary
        
        Returns:
            Dictionary containing discovered cluster information
        """
        if not PARAMIKO_AVAILABLE:
            raise ValueError("paramiko is required for SSH-based discovery. Please install: pip install paramiko")
        
        discovered_nodes = []
        errors = []
        
        for node_info in nodes:
            node_ip = node_info.get("ip") or node_info.get("hostname")
            node_hostname = node_info.get("hostname") or node_ip
            
            if not node_ip:
                errors.append(f"Node missing IP/hostname: {node_info}")
                continue
            
            try:
                node_data = ClusterDiscoveryService._discover_node_via_ssh(
                    node_ip, node_hostname, ssh_config
                )
                discovered_nodes.append(node_data)
            except Exception as e:
                errors.append(f"Node {node_ip}: {str(e)}")
                logger.error(f"Error discovering node {node_ip}: {e}", exc_info=True)
        
        if not discovered_nodes:
            raise ValueError(f"Failed to discover any nodes. Errors: {'; '.join(errors)}")
        
        # Determine cluster type
        engines = [n.get('engine') for n in discovered_nodes if n.get('engine')]
        if not engines:
            raise ValueError("Could not determine database engine")
        
        engine = engines[0]  # Assume all nodes have same engine
        
        # Determine primary/replica roles
        primary_node = None
        replica_nodes = []
        
        for node in discovered_nodes:
            if (node.get("role") or "") == "pgbouncer":
                continue
            if (node.get("role") or "") == "sentinel":
                continue
            if node.get('role') == 'primary' or not node.get('is_replica'):
                if primary_node is None:
                    primary_node = node
            else:
                replica_nodes.append(node)
        
        # If no primary found, assume first database node is primary
        if primary_node is None:
            db_nodes = [n for n in discovered_nodes if (n.get("role") or "") not in ("pgbouncer", "sentinel")]
            if db_nodes:
                primary_node = db_nodes[0]
                primary_node['role'] = 'primary'
        
        # Get databases, users, extensions from primary
        databases = primary_node.get('databases', []) if primary_node else []
        users = primary_node.get('users', []) if primary_node else []
        extensions = primary_node.get('extensions', []) if primary_node else []

        is_galera = any(n.get("galera") for n in discovered_nodes)
        if is_galera:
            repl_type = "galera"
        elif engine in ("mysql", "mariadb", "percona"):
            repl_type = "mysql_replication" if replica_nodes else "standalone"
        elif engine in ("redis", "valkey"):
            if any((n.get("sentinel") or {}).get("present") for n in discovered_nodes):
                repl_type = "redis_sentinel"
            else:
                repl_type = "redis_replication" if replica_nodes else "standalone"
        elif engine == "clickhouse":
            repl_type = "clickhouse" if replica_nodes or len(discovered_nodes) > 1 else "standalone"
        elif engine in ("mssql", "sqlserver"):
            repl_type = "standalone"
        elif engine in ("mongodb", "percona-mongodb"):
            repl_type = "mongodb_replicaset" if replica_nodes or any(n.get("repl_set_name") for n in discovered_nodes) else "standalone"
        else:
            repl_type = "streaming_replication" if replica_nodes else "standalone"

        proxysql_hosts = [
            {
                "ip": n.get("ip"),
                "hostname": n.get("hostname"),
                **(n.get("proxysql") or {}),
            }
            for n in discovered_nodes
            if (n.get("proxysql") or {}).get("present")
        ]
        haproxy_hosts = [
            {
                "ip": n.get("ip"),
                "hostname": n.get("hostname"),
                **(n.get("haproxy") or {}),
            }
            for n in discovered_nodes
            if (n.get("haproxy") or {}).get("present")
        ]
        pgbouncer_hosts = [
            {
                "ip": n.get("ip"),
                "hostname": n.get("hostname"),
                **(n.get("pgbouncer") or {}),
            }
            for n in discovered_nodes
            if (n.get("pgbouncer") or {}).get("present")
        ]
        recommendations = [
            "Self-managed import detects exporters and installs any that are missing "
            "(node_exporter + engine exporter). Database engines are never reinstalled.",
            "Exporters are required for dashboard health, alerts, and metrics.",
        ]
        if proxysql_hosts:
            recommendations.append(
                f"ProxySQL detected on {len(proxysql_hosts)} host(s); import will register "
                "endpoints/labels for Prometheus scraping (metrics :6070)."
            )
        if haproxy_hosts:
            recommendations.append(
                f"HAProxy detected on {len(haproxy_hosts)} host(s); import will register "
                "load_balancer endpoints for monitoring."
            )
        if pgbouncer_hosts:
            recommendations.append(
                f"PgBouncer detected on {len(pgbouncer_hosts)} host(s); import will install "
                "pgbouncer_exporter on :9127 when it is missing and register it for Prometheus."
            )
        etcd_hosts = ClusterDiscoveryService.etcd_hosts_from_nodes(discovered_nodes)
        uses_patroni = any(n.get("patroni") for n in discovered_nodes)
        if uses_patroni and etcd_hosts:
            recommendations.append(
                f"Patroni etcd detected on {len(etcd_hosts)} host(s); import will register "
                "native metrics on :2379. etcd is not installed."
            )
        sentinel_hosts = ClusterDiscoveryService.sentinel_hosts_from_nodes(discovered_nodes)
        if sentinel_hosts:
            recommendations.append(
                f"Redis Sentinel detected on {len(sentinel_hosts)} host(s); import will register "
                ":26379 and topology redis-sentinel. Sentinel is not installed."
            )
        
        return {
            "cluster_type": "self_managed",
            "engine": engine,
            "version": primary_node.get('version') if primary_node else None,
            "nodes": discovered_nodes,
            "primary_node": {
                "ip": primary_node.get('ip'),
                "hostname": primary_node.get('hostname'),
                "port": primary_node.get('port'),
                "data_directory": primary_node.get('data_directory'),
            } if primary_node else None,
            "replica_nodes": [
                {
                    "ip": n.get('ip'),
                    "hostname": n.get('hostname'),
                    "port": n.get('port'),
                    "data_directory": n.get('data_directory'),
                }
                for n in replica_nodes
            ],
            "databases": databases,
            "users": users,
            "extensions": extensions,
            "replication": {
                "type": repl_type,
                "synchronous": bool(is_galera),
                "replicas": len(replica_nodes),
                "galera": is_galera,
                "patroni": uses_patroni,
                "sentinel": bool(sentinel_hosts),
            },
            "infra": {
                "proxysql_hosts": proxysql_hosts,
                "haproxy_hosts": haproxy_hosts,
                "pgbouncer_hosts": pgbouncer_hosts,
                "etcd_hosts": etcd_hosts if uses_patroni else [],
                "sentinel_hosts": sentinel_hosts,
            },
            "warnings": errors if errors else [],
            "recommendations": recommendations,
        }

    @staticmethod
    def etcd_hosts_from_nodes(nodes) -> list:
        """Union of etcd client endpoints already running for Patroni. Does not invent hosts."""
        hosts = []
        seen = set()
        for node in nodes or []:
            if not isinstance(node, dict) or not node.get("patroni"):
                continue
            etcd = node.get("etcd") if isinstance(node.get("etcd"), dict) else {}
            if not etcd.get("present"):
                continue
            raw_hosts = etcd.get("hosts") or [
                {"ip": node.get("ip"), "client_port": etcd.get("client_port") or 2379}
            ]
            for entry in raw_hosts:
                if isinstance(entry, str):
                    ip = entry.split(":")[0].strip()
                    port_txt = entry.split(":")[1] if ":" in entry else "2379"
                    port = int(port_txt) if port_txt.isdigit() else 2379
                elif isinstance(entry, dict):
                    ip = (entry.get("ip") or "").strip()
                    try:
                        port = int(entry.get("client_port") or entry.get("port") or 2379)
                    except (TypeError, ValueError):
                        port = 2379
                else:
                    continue
                if not ip or ip in seen:
                    continue
                seen.add(ip)
                hosts.append({
                    "ip": ip,
                    "hostname": node.get("hostname") if ip == node.get("ip") else ip,
                    "client_port": port,
                })
        return hosts

    @staticmethod
    def _probe_patroni_etcd(ssh, node_ip: str):
        """Read etcd members from a running Patroni node. Returns None when etcd is not in use."""
        script = r"""
python3 - <<'PY'
import glob, os, re, subprocess
local = False
try:
    st = subprocess.check_output("systemctl is-active etcd 2>/dev/null || true", shell=True, text=True)
    lines = [x.strip() for x in st.splitlines() if x.strip()]
    local = bool(lines and lines[0] == "active")
except Exception:
    local = False
if not local:
    try:
        ss = subprocess.check_output("ss -lnt 2>/dev/null || netstat -lnt 2>/dev/null || true", shell=True, text=True)
        local = bool(re.search(r":2379\b", ss))
    except Exception:
        local = False
text = ""
paths = ["/etc/patroni.yml"] + glob.glob("/etc/patroni/*.yml") + glob.glob("/etc/patroni/*.yaml")
for path in paths:
    if not os.path.isfile(path):
        continue
    try:
        text += open(path, errors="ignore").read() + "\n"
    except Exception:
        try:
            text += subprocess.check_output(["sudo", "-n", "cat", path], text=True, stderr=subprocess.DEVNULL)
        except Exception:
            pass
block = ""
match = re.search(r"(?ms)^etcd3?:\s*\n(.*?)(?=^[A-Za-z0-9_]+\s*:|\Z)", text)
if match:
    block = match.group(1)
found = re.findall(r"([A-Za-z0-9.\-]+:\d+)", block)
print("1" if local else "0")
print(",".join(found))
PY
"""
        try:
            stdin, stdout, stderr = ssh.exec_command(script, timeout=8)
            raw = (stdout.read().decode("utf-8") or "").strip().splitlines()
        except Exception as exc:
            logger.debug("Patroni etcd probe failed on %s: %s", node_ip, exc)
            return None
        local = bool(raw and raw[0].strip() == "1")
        configured = []
        if len(raw) > 1 and raw[1].strip():
            configured = [part.strip() for part in raw[1].split(",") if part.strip()]
        hosts = []
        seen = set()
        for item in configured:
            ip = item.split(":")[0].strip()
            port_txt = item.split(":")[1] if ":" in item else "2379"
            port = int(port_txt) if port_txt.isdigit() else 2379
            if ip and ip not in seen:
                seen.add(ip)
                hosts.append({"ip": ip, "client_port": port})
        if local and node_ip not in seen:
            hosts.insert(0, {"ip": node_ip, "client_port": 2379})
        if not hosts:
            return None
        return {"present": True, "client_port": hosts[0]["client_port"], "hosts": hosts}

    @staticmethod
    def sentinel_hosts_from_nodes(nodes) -> list:
        """Sentinel processes already running. Does not invent a Sentinel."""
        hosts = []
        seen = set()
        for node in nodes or []:
            if not isinstance(node, dict):
                continue
            sentinel = node.get("sentinel") if isinstance(node.get("sentinel"), dict) else {}
            if not sentinel.get("present"):
                continue
            ip = (node.get("ip") or "").strip()
            if not ip or ip in seen:
                continue
            seen.add(ip)
            try:
                port = int(sentinel.get("port") or 26379)
            except (TypeError, ValueError):
                port = 26379
            quorum = sentinel.get("quorum")
            try:
                quorum = int(quorum) if quorum is not None else None
            except (TypeError, ValueError):
                quorum = None
            hosts.append({
                "ip": ip,
                "hostname": node.get("hostname") or ip,
                "port": port,
                "master_name": sentinel.get("master_name") or "mymaster",
                "quorum": quorum,
            })
        return hosts

    @staticmethod
    def _probe_redis_sentinel(ssh):
        """Return Sentinel details when a process is already listening. None otherwise."""
        script = r"""
python3 - <<'PY'
import glob, os, re, subprocess
active = False
try:
    st = subprocess.check_output(
        "systemctl is-active redis-sentinel 2>/dev/null; "
        "systemctl is-active valkey-sentinel 2>/dev/null; true",
        shell=True, text=True,
    )
    active = any(line.strip() == "active" for line in st.splitlines())
except Exception:
    active = False
listening = False
try:
    ss = subprocess.check_output("ss -lnt 2>/dev/null || netstat -lnt 2>/dev/null || true", shell=True, text=True)
    listening = bool(re.search(r":26379\b", ss))
except Exception:
    listening = False
if not active and not listening:
    try:
        ps = subprocess.check_output("ps -eo comm,args 2>/dev/null || true", shell=True, text=True)
        for line in ps.splitlines():
            parts = line.split(None, 1)
            if not parts:
                continue
            comm, args = parts[0], (parts[1] if len(parts) > 1 else "")
            if comm in ("redis-sentinel", "valkey-sentinel"):
                active = True
                break
            if comm in ("redis-server", "valkey-server") and "--sentinel" in args.split():
                active = True
                break
    except Exception:
        active = False
print("1" if (active or listening) else "0")
text = ""
paths = [
    "/etc/redis/sentinel.conf",
    "/etc/redis/redis-sentinel.conf",
    "/etc/sentinel.conf",
] + glob.glob("/etc/redis/sentinel*.conf") + glob.glob("/etc/valkey/sentinel*.conf")
for path in paths:
    if os.path.isfile(path):
        try:
            text += open(path, errors="ignore").read() + "\n"
        except Exception:
            try:
                text += subprocess.check_output(["sudo", "-n", "cat", path], text=True, stderr=subprocess.DEVNULL)
            except Exception:
                pass
mon = re.search(r"(?m)^sentinel monitor\s+(\S+)\s+(\S+)\s+(\d+)\s+(\d+)", text)
port = re.search(r"(?m)^port\s+(\d+)", text)
if mon:
    print("monitor {0} {1} {2} {3}".format(mon.group(1), mon.group(2), mon.group(3), mon.group(4)))
else:
    print("monitor")
print("port {0}".format(port.group(1) if port else ""))
cli = ""
for cmd in (
    "redis-cli -p 26379 --raw --no-auth-warning SENTINEL masters",
    "valkey-cli -p 26379 --raw --no-auth-warning SENTINEL masters",
):
    try:
        cli = subprocess.check_output(cmd, shell=True, text=True, stderr=subprocess.DEVNULL, timeout=5)
        if cli.strip():
            break
    except Exception:
        cli = ""
print("---cli---")
print(cli)
PY
"""
        try:
            _stdin, stdout, _stderr = ssh.exec_command(script, timeout=20)
            raw = (stdout.read().decode("utf-8") or "").splitlines()
        except Exception as exc:
            logger.debug("Redis Sentinel probe failed: %s", exc)
            return None
        if not raw or raw[0].strip() != "1":
            return None
        import re
        info = {"present": True, "port": 26379, "master_name": None, "quorum": None}
        cli_at = None
        for idx, line in enumerate(raw[1:], start=1):
            if line.strip() == "---cli---":
                cli_at = idx
                break
            if line.startswith("monitor ") and line.strip() != "monitor":
                parts = line.split()
                if len(parts) >= 5:
                    info["master_name"] = parts[1]
                    info["master_ip"] = parts[2]
                    info["master_port"] = int(parts[3]) if parts[3].isdigit() else 6379
                    info["quorum"] = int(parts[4]) if parts[4].isdigit() else None
            elif line.startswith("port ") and line.split()[-1].isdigit():
                info["port"] = int(line.split()[-1])
        if cli_at is not None:
            cli_lines = []
            for ln in raw[cli_at + 1:]:
                s = ln.strip()
                if "NOAUTH" in s or s.startswith("ERR") or s.startswith("Warning"):
                    continue
                s = re.sub(r"^(?:\d+\)\s*)+", "", s).strip().strip('"')
                cli_lines.append(s)
            while cli_lines and cli_lines[-1] == "":
                cli_lines.pop()
            pairs = {}
            idx = 0
            while idx + 1 < len(cli_lines):
                pairs[cli_lines[idx]] = cli_lines[idx + 1]
                idx += 2
                if cli_lines[idx - 2] == "quorum" and "name" in pairs:
                    break
            if pairs.get("name"):
                info["master_name"] = pairs.get("name") or info.get("master_name")
                if str(pairs.get("quorum") or "").isdigit():
                    info["quorum"] = int(pairs["quorum"])
                if pairs.get("ip"):
                    info["master_ip"] = pairs["ip"]
                if str(pairs.get("port") or "").isdigit():
                    info["master_port"] = int(pairs["port"])
        if not info.get("master_name"):
            info["master_name"] = "mymaster"
        return info

    @staticmethod
    def _discover_node_via_ssh(
        node_ip: str,
        node_hostname: str,
        ssh_config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        Discover information about a single node via SSH.
        
        Args:
            node_ip: Node IP address
            node_hostname: Node hostname
            ssh_config: SSH configuration
        
        Returns:
            Dictionary containing node information
        """
        if not PARAMIKO_AVAILABLE:
            raise ValueError("paramiko is required for SSH-based discovery")
        
        import paramiko
        import os
        
        ssh = paramiko.SSHClient()
        ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        
        connect_kwargs = {
            'hostname': node_ip,
            'port': ssh_config.get('port', 22),
            'username': ssh_config.get('user'),
            'timeout': 10,
        }
        
        if ssh_config.get('key_path'):
            key_path = os.path.expanduser(ssh_config['key_path'])
            if os.path.exists(key_path):
                connect_kwargs['key_filename'] = key_path
        elif ssh_config.get('password'):
            connect_kwargs['password'] = ssh_config['password']
        
        try:
            ssh.connect(**connect_kwargs)
            
            # Detect engine (PostgreSQL or Redis)
            engine = None
            version = None
            port = None
            data_directory = None
            role = 'primary'
            is_replica = False
            patroni_active = False
            etcd_info = None
            sentinel_info = None
            
            # Try PostgreSQL first
            pg_version_cmd = "psql --version 2>/dev/null | head -1 || echo ''"
            stdin, stdout, stderr = ssh.exec_command(pg_version_cmd, timeout=5)
            pg_version_output = stdout.read().decode('utf-8').strip()
            
            if pg_version_output and 'postgres' in pg_version_output.lower():
                engine = 'postgresql'
                # Extract version
                import re
                version_match = re.search(r'(\d+\.\d+)', pg_version_output)
                version = version_match.group(1) if version_match else "14"

                # Prefer Patroni role when available (HA clusters)
                patroni_role = None
                stdin, stdout, stderr = ssh.exec_command(
                    "systemctl is-active patroni 2>/dev/null || echo inactive",
                    timeout=5,
                )
                patroni_lines = stdout.read().decode("utf-8").strip().splitlines()
                patroni_active = bool(patroni_lines and patroni_lines[0].strip() == "active")
                if patroni_active:
                    stdin, stdout, stderr = ssh.exec_command(
                        "curl -sf http://127.0.0.1:8008/patroni 2>/dev/null || curl -sf http://127.0.0.1:8008 2>/dev/null || echo ''",
                        timeout=5,
                    )
                    patroni_json = stdout.read().decode("utf-8").strip()
                    if patroni_json:
                        try:
                            import json as _json
                            pdata = _json.loads(patroni_json)
                            role_raw = (pdata.get("role") or pdata.get("state") or "").lower()
                            if "leader" in role_raw or role_raw == "master":
                                patroni_role = "primary"
                            elif "replica" in role_raw or "standby" in role_raw:
                                patroni_role = "replica"
                        except Exception:
                            pass
                
                # Get PostgreSQL port
                port_cmd = "sudo -n -u postgres psql -t -c \"SHOW port;\" 2>/dev/null | head -1 | tr -d ' ' || echo '5432'"
                stdin, stdout, stderr = ssh.exec_command(port_cmd, timeout=5)
                port_output = stdout.read().decode('utf-8').strip()
                port = int(port_output) if port_output.isdigit() else 5432
                
                # Get data directory
                data_dir_cmd = "sudo -n -u postgres psql -t -c \"SHOW data_directory;\" 2>/dev/null | head -1 | tr -d ' ' || echo ''"
                stdin, stdout, stderr = ssh.exec_command(data_dir_cmd, timeout=5)
                data_directory = stdout.read().decode('utf-8').strip()
                
                if patroni_role:
                    role = patroni_role
                    is_replica = patroni_role == "replica"
                else:
                    # Prefer live SQL recovery check (works for streaming replicas without Patroni)
                    recovery_sql = (
                        f"sudo -n -u postgres psql -p {port or 5432} -t -A "
                        f"-c \"SELECT pg_is_in_recovery();\" 2>/dev/null || echo ''"
                    )
                    stdin, stdout, stderr = ssh.exec_command(recovery_sql, timeout=5)
                    recovery_sql_out = stdout.read().decode("utf-8").strip().lower()
                    if recovery_sql_out in ("t", "true", "1", "yes"):
                        is_replica = True
                        role = "replica"
                    elif data_directory:
                        recovery_cmd = (
                            f"sudo -n test -f {data_directory}/standby.signal && echo 'yes' || "
                            f"sudo -n test -f {data_directory}/recovery.signal && echo 'yes' || echo 'no'"
                        )
                        stdin, stdout, stderr = ssh.exec_command(recovery_cmd, timeout=5)
                        recovery_output = stdout.read().decode("utf-8").strip()
                        if recovery_output == "yes":
                            is_replica = True
                            role = "replica"
                
                # Try to get port from postgresql.conf
                if not port or port == 5432:
                    conf_cmd = f"sudo -n grep '^port' {data_directory}/postgresql.conf 2>/dev/null | head -1 | awk '{{print $3}}' | tr -d '#' | tr -d ' ' || echo '5432'"
                    stdin, stdout, stderr = ssh.exec_command(conf_cmd, timeout=5)
                    conf_port = stdout.read().decode('utf-8').strip()
                    if conf_port.isdigit():
                        port = int(conf_port)
            
            # Try MySQL / MariaDB / Percona / Galera if PostgreSQL not found
            galera = False
            if not engine:
                import re
                mysql_svc = (
                    "systemctl is-active mysql 2>/dev/null || "
                    "systemctl is-active mariadb 2>/dev/null || "
                    "systemctl is-active mysqld 2>/dev/null || echo inactive"
                )
                stdin, stdout, stderr = ssh.exec_command(mysql_svc, timeout=5)
                svc_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
                svc_active = any(line.strip() == "active" for line in svc_lines)

                mysql_ver_cmd = (
                    "mysql --version 2>/dev/null || mariadb --version 2>/dev/null || echo ''"
                )
                stdin, stdout, stderr = ssh.exec_command(mysql_ver_cmd, timeout=5)
                mysql_ver_out = (stdout.read().decode("utf-8") or "").strip()

                port_listen_cmd = (
                    "ss -lnt 2>/dev/null | awk '$4 ~ /:3306$/ {print 1; exit}' || "
                    "netstat -lnt 2>/dev/null | awk '$4 ~ /:3306$/ {print 1; exit}' || true"
                )
                stdin, stdout, stderr = ssh.exec_command(port_listen_cmd, timeout=5)
                port_3306 = (stdout.read().decode("utf-8") or "").strip() == "1"

                if svc_active or port_3306 or (
                    mysql_ver_out and ("mysql" in mysql_ver_out.lower() or "mariadb" in mysql_ver_out.lower())
                ):
                    # Prefer socket admin; fall back to debian-sys-maint (Ubuntu packages)
                    def _mysql_q(sql: str) -> str:
                        sql_q = repr(sql)
                        cmd = (
                            f"sudo -n mysql -N -e {sql_q} 2>/dev/null || "
                            f"sudo -n mariadb -N -e {sql_q} 2>/dev/null || "
                            "("
                            "MP=$(sudo -n sed -n 's/^password[[:space:]]*=[[:space:]]*//p' /etc/mysql/debian.cnf 2>/dev/null | head -1); "
                            "MU=$(sudo -n sed -n 's/^user[[:space:]]*=[[:space:]]*//p' /etc/mysql/debian.cnf 2>/dev/null | head -1); "
                            "if [ -n \"$MP\" ]; then mysql -u\"${MU:-debian-sys-maint}\" -p\"$MP\" -N -e "
                            f"{sql_q} 2>/dev/null; fi"
                            ") || echo ''"
                        )
                        stdin, stdout, stderr = ssh.exec_command(cmd, timeout=10)
                        return (stdout.read().decode("utf-8") or "").strip()

                    # Prefer mysqld --version (server) over mysql client "Ver 15.1"
                    stdin, stdout, stderr = ssh.exec_command(
                        "mysqld --version 2>/dev/null || mariadbd --version 2>/dev/null || echo ''",
                        timeout=5,
                    )
                    mysqld_ver_out = (stdout.read().decode("utf-8") or "").strip()

                    ver_row = _mysql_q("SELECT VERSION();")
                    if not ver_row:
                        ver_row = mysqld_ver_out or mysql_ver_out
                    ver_l = (ver_row or "").lower()
                    if "mariadb" in ver_l:
                        engine = "mariadb"
                    elif "percona" in ver_l:
                        engine = "percona"
                    else:
                        engine = "mysql"
                    # Prefer 10.x / 8.x server versions; avoid mysql-client "15.1"
                    version_match = re.search(
                        r"(?:Distrib|MariaDB|mysqld)\s+(\d+\.\d+(?:\.\d+)?)",
                        ver_row or "",
                        re.I,
                    ) or re.search(r"(\d+\.\d+(?:\.\d+)?)", ver_row or "")
                    version = version_match.group(1) if version_match else "8.0"
                    if version.startswith("15."):
                        # Client protocol artefact — try mysqld line again
                        m2 = re.search(r"(\d+\.\d+(?:\.\d+)?)", mysqld_ver_out or "")
                        if m2:
                            version = m2.group(1)

                    port_row = _mysql_q("SELECT @@port;")
                    port = int(port_row) if port_row.isdigit() else 3306

                    datadir_row = _mysql_q("SELECT @@datadir;")
                    data_directory = datadir_row or ""

                    # Galera? SQL status/variables, else config files (works when root needs password)
                    wsrep_on = _mysql_q("SHOW VARIABLES LIKE 'wsrep_on';").lower()
                    wsrep_size = _mysql_q("SHOW STATUS LIKE 'wsrep_cluster_size';")
                    size_val = ""
                    if wsrep_size:
                        parts = wsrep_size.split()
                        size_val = parts[-1] if parts else ""
                    stdin, stdout, stderr = ssh.exec_command(
                        "grep -RhsE '^[[:space:]]*wsrep_on[[:space:]]*=[[:space:]]*ON' "
                        "/etc/mysql /etc/my.cnf /etc/my.cnf.d 2>/dev/null | head -1 || true",
                        timeout=5,
                    )
                    wsrep_cfg = (stdout.read().decode("utf-8") or "").strip()
                    stdin, stdout, stderr = ssh.exec_command(
                        "ss -lnt 2>/dev/null | awk '$4 ~ /:4567$/ {print 1; exit}' || true",
                        timeout=5,
                    )
                    galera_port = (stdout.read().decode("utf-8") or "").strip() == "1"
                    if (
                        "on" in wsrep_on
                        or (size_val.isdigit() and int(size_val) > 0)
                        or bool(wsrep_cfg)
                        or galera_port
                    ):
                        galera = True
                        role = "primary"  # multi-primary; topology set at cluster level
                        is_replica = False
                    else:
                        # Async replica: replica/slave status or read_only
                        stdin, stdout, stderr = ssh.exec_command(
                            "sudo -n mysql -e 'SHOW REPLICA STATUS\\G' 2>/dev/null | "
                            "grep -E 'Source_Host|Master_Host' | head -1 || "
                            "sudo -n mysql -e 'SHOW SLAVE STATUS\\G' 2>/dev/null | "
                            "grep -E 'Master_Host|Source_Host' | head -1 || "
                            "sudo -n mariadb -e 'SHOW SLAVE STATUS\\G' 2>/dev/null | "
                            "grep -E 'Master_Host|Source_Host' | head -1 || true",
                            timeout=8,
                        )
                        replica_host_line = (stdout.read().decode("utf-8") or "").strip()
                        read_only = _mysql_q("SELECT @@read_only;")
                        # Source_Host/Master_Host empty means not a replica
                        host_val = ""
                        if ":" in replica_host_line:
                            host_val = replica_host_line.split(":", 1)[-1].strip()
                        if host_val:
                            is_replica = True
                            role = "replica"
                        elif read_only.strip() == "1":
                            is_replica = True
                            role = "replica"
                        else:
                            is_replica = False
                            role = "primary"

            # Try ClickHouse if PostgreSQL/MySQL not found
            http_port = None
            native_port = None
            if not engine:
                import re
                stdin, stdout, stderr = ssh.exec_command(
                    "systemctl is-active clickhouse-server 2>/dev/null || echo inactive",
                    timeout=5,
                )
                ch_active = (stdout.read().decode("utf-8") or "").strip().splitlines()
                ch_svc = bool(ch_active) and ch_active[0].strip() == "active"
                stdin, stdout, stderr = ssh.exec_command(
                    "ss -lnt 2>/dev/null | awk '$4 ~ /:(8123|9000)$/ {print 1; exit}' || true",
                    timeout=5,
                )
                ch_port_open = (stdout.read().decode("utf-8") or "").strip() == "1"
                stdin, stdout, stderr = ssh.exec_command(
                    "clickhouse-client --version 2>/dev/null | head -1 || "
                    "clickhouse --version 2>/dev/null | head -1 || echo ''",
                    timeout=5,
                )
                ch_ver_cli = (stdout.read().decode("utf-8") or "").strip()
                if ch_svc or ch_port_open or "clickhouse" in ch_ver_cli.lower():
                    engine = "clickhouse"

                    def _ch_q(sql: str) -> str:
                        from urllib.parse import quote
                        url = "http://127.0.0.1:8123/?query=" + quote(sql)
                        cmd = f"curl -sf --max-time 5 {repr(url)} || clickhouse-client -q {repr(sql)} 2>/dev/null || echo ''"
                        stdin, stdout, stderr = ssh.exec_command(cmd, timeout=8)
                        return (stdout.read().decode("utf-8") or "").strip()

                    ver_row = _ch_q("SELECT version()")
                    version_match = re.search(r"(\d+\.\d+(?:\.\d+)?)", ver_row or ch_ver_cli or "")
                    version = version_match.group(1) if version_match else "24.3"
                    native_port = 9000
                    http_port = 8123
                    port = native_port
                    data_directory = "/var/lib/clickhouse"
                    replica_num = _ch_q(
                        "SELECT toString(replica_num) FROM system.clusters WHERE is_local = 1 LIMIT 1"
                    )
                    if replica_num.isdigit() and int(replica_num) > 1:
                        role = "replica"
                        is_replica = True
                    else:
                        role = "primary"
                        is_replica = False

            # Try Microsoft SQL Server if PostgreSQL/MySQL/ClickHouse not found
            if not engine:
                import re
                stdin, stdout, stderr = ssh.exec_command(
                    "systemctl is-active mssql-server 2>/dev/null || echo inactive",
                    timeout=5,
                )
                mssql_active = (stdout.read().decode("utf-8") or "").strip().splitlines()
                mssql_svc = bool(mssql_active) and mssql_active[0].strip() == "active"
                stdin, stdout, stderr = ssh.exec_command(
                    "ss -lnt 2>/dev/null | awk '$4 ~ /:1433$/ {print 1; exit}' || true",
                    timeout=5,
                )
                mssql_port_open = (stdout.read().decode("utf-8") or "").strip() == "1"
                stdin, stdout, stderr = ssh.exec_command(
                    "test -x /opt/mssql/bin/sqlservr && /opt/mssql/bin/sqlservr --version 2>/dev/null | head -3 || "
                    "which sqlcmd >/dev/null 2>&1 && sqlcmd -? 2>&1 | head -1 || echo ''",
                    timeout=8,
                )
                mssql_banner = (stdout.read().decode("utf-8") or "").strip()
                if mssql_svc or mssql_port_open or "sql server" in mssql_banner.lower() or "microsoft" in mssql_banner.lower():
                    engine = "mssql"
                    version_match = re.search(r"(20\d{2})", mssql_banner or "")
                    version = version_match.group(1) if version_match else "2022"
                    port = 1433
                    data_directory = "/var/opt/mssql"
                    role = "primary"
                    is_replica = False

            # Try MongoDB if PostgreSQL/MySQL/ClickHouse/MSSQL not found
            repl_set_name = None
            if not engine:
                import re
                stdin, stdout, stderr = ssh.exec_command(
                    "systemctl is-active mongod 2>/dev/null || "
                    "systemctl is-active mongodb 2>/dev/null || echo inactive",
                    timeout=5,
                )
                mongo_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
                mongo_active = any(x.strip() == "active" for x in mongo_lines)
                stdin, stdout, stderr = ssh.exec_command(
                    "ss -lnt 2>/dev/null | awk '$4 ~ /:27017$/ {print 1; exit}' || true",
                    timeout=5,
                )
                mongo_port_open = (stdout.read().decode("utf-8") or "").strip() == "1"
                stdin, stdout, stderr = ssh.exec_command(
                    "mongod --version 2>/dev/null | head -3 || echo ''",
                    timeout=5,
                )
                mongod_ver = (stdout.read().decode("utf-8") or "").strip()
                if mongo_active or mongo_port_open or "db version" in mongod_ver.lower():
                    engine = "mongodb"
                    version_match = re.search(r"db version v?(\d+\.\d+(?:\.\d+)?)", mongod_ver, re.I)
                    version = version_match.group(1) if version_match else "7.0"
                    stdin, stdout, stderr = ssh.exec_command(
                        "awk '/^[[:space:]]*port:/{print $2; exit}' /etc/mongod.conf 2>/dev/null || echo 27017",
                        timeout=5,
                    )
                    port_row = (stdout.read().decode("utf-8") or "").strip()
                    port = int(port_row) if port_row.isdigit() else 27017
                    data_directory = "/var/lib/mongodb"
                    stdin, stdout, stderr = ssh.exec_command(
                        "awk '/replSetName:/{print $2; exit}' /etc/mongod.conf 2>/dev/null || true",
                        timeout=5,
                    )
                    repl_set_name = (stdout.read().decode("utf-8") or "").strip() or None
                    role_cmd = (
                        "mongosh --quiet --eval 'const h=db.hello();"
                        " if (h.arbiterOnly) print(\"arbiter\");"
                        " else if (h.isWritablePrimary||h.ismaster) print(\"primary\");"
                        " else if (h.secondary) print(\"replica\");"
                        " else print(\"primary\");' 2>/dev/null || "
                        "mongo --quiet --eval 'var h=db.isMaster();"
                        " if (h.arbiterOnly) print(\"arbiter\");"
                        " else if (h.ismaster) print(\"primary\");"
                        " else if (h.secondary) print(\"replica\");"
                        " else print(\"primary\");' 2>/dev/null || echo primary"
                    )
                    stdin, stdout, stderr = ssh.exec_command(role_cmd, timeout=8)
                    role_out = (stdout.read().decode("utf-8") or "").strip().splitlines()
                    role_word = (role_out[-1].strip().lower() if role_out else "primary")
                    if role_word == "replica":
                        role = "replica"
                        is_replica = True
                    elif role_word == "arbiter":
                        role = "arbiter"
                        is_replica = False
                    else:
                        role = "primary"
                        is_replica = False

            # Try Redis / Valkey if PostgreSQL/MySQL/ClickHouse/MongoDB not found
            if not engine:
                import re
                redis_svc = (
                    "systemctl is-active redis-server 2>/dev/null || "
                    "systemctl is-active redis 2>/dev/null || "
                    "systemctl is-active valkey 2>/dev/null || echo inactive"
                )
                stdin, stdout, stderr = ssh.exec_command(redis_svc, timeout=5)
                redis_svc_lines = (stdout.read().decode("utf-8") or "").strip().splitlines()
                redis_active = any(x.strip() == "active" for x in redis_svc_lines)
                stdin, stdout, stderr = ssh.exec_command(
                    "ss -lnt 2>/dev/null | awk '$4 ~ /:6379$/ {print 1; exit}' || true",
                    timeout=5,
                )
                redis_port_open = (stdout.read().decode("utf-8") or "").strip() == "1"
                redis_version_cmd = (
                    "redis-cli --version 2>/dev/null | head -1 || "
                    "valkey-cli --version 2>/dev/null | head -1 || echo ''"
                )
                stdin, stdout, stderr = ssh.exec_command(redis_version_cmd, timeout=5)
                redis_version_output = stdout.read().decode('utf-8').strip()
                
                if redis_active or redis_port_open or (
                    redis_version_output
                    and ("redis" in redis_version_output.lower() or "valkey" in redis_version_output.lower())
                ):
                    engine = "valkey" if "valkey" in (redis_version_output or "").lower() else "redis"
                    version_match = re.search(r'(\d+\.\d+)', redis_version_output or "")
                    version = version_match.group(1) if version_match else "7.0"
                    
                    # requirepass blocks unauthenticated CONFIG/INFO. Read it locally and do not print it.
                    port_cmd = (
                        "pass=$(sudo awk '/^requirepass[[:space:]]/{print $2; exit}' "
                        "/etc/redis/redis.conf /etc/valkey/valkey.conf 2>/dev/null); "
                        "auth=(); [ -n \"$pass\" ] && auth=(-a \"$pass\" --no-auth-warning); "
                        "redis-cli \"${auth[@]}\" CONFIG GET port 2>/dev/null | tail -1 || "
                        "valkey-cli \"${auth[@]}\" CONFIG GET port 2>/dev/null | tail -1 || echo '6379'"
                    )
                    stdin, stdout, stderr = ssh.exec_command(port_cmd, timeout=5)
                    port_output = stdout.read().decode('utf-8').strip()
                    port = int(port_output) if port_output.isdigit() else 6379
                    
                    role_cmd = (
                        "pass=$(sudo awk '/^requirepass[[:space:]]/{print $2; exit}' "
                        "/etc/redis/redis.conf /etc/valkey/valkey.conf 2>/dev/null); "
                        "auth=(); [ -n \"$pass\" ] && auth=(-a \"$pass\" --no-auth-warning); "
                        "role=$(redis-cli \"${auth[@]}\" INFO replication 2>/dev/null | awk -F: '/^role:/{gsub(/\\r/,\"\",$2); print $2; exit}'); "
                        "[ -z \"$role\" ] && role=$(valkey-cli \"${auth[@]}\" INFO replication 2>/dev/null | awk -F: '/^role:/{gsub(/\\r/,\"\",$2); print $2; exit}'); "
                        "echo \"${role:-master}\""
                    )
                    stdin, stdout, stderr = ssh.exec_command(role_cmd, timeout=5)
                    role_output = stdout.read().decode('utf-8').strip()
                    if role_output:
                        role = 'primary' if role_output.lower() == 'master' else 'replica'
                        is_replica = (role == 'replica')

            if engine in ("redis", "valkey"):
                sentinel_info = ClusterDiscoveryService._probe_redis_sentinel(ssh)
            
            # Sidecar infra: ProxySQL / HAProxy / PgBouncer.
            # PgBouncer is probed before the engine check so a pooler-only host
            # can still be registered on a PostgreSQL import.
            proxysql_info: Optional[Dict[str, Any]] = None
            haproxy_info: Optional[Dict[str, Any]] = None
            pgbouncer_info: Optional[Dict[str, Any]] = None
            try:
                def _port_open(p: int) -> bool:
                    cmd = (
                        f"ss -lnt 2>/dev/null | awk '$4 ~ /:{p}$/ {{print 1; exit}}' || "
                        f"netstat -lnt 2>/dev/null | awk '$4 ~ /:{p}$/ {{print 1; exit}}' || true"
                    )
                    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=5)
                    return (stdout.read().decode("utf-8") or "").strip() == "1"

                stdin, stdout, stderr = ssh.exec_command(
                    "systemctl is-active proxysql 2>/dev/null || echo inactive",
                    timeout=5,
                )
                px_active = (stdout.read().decode("utf-8") or "").strip().splitlines()
                px_ok = (px_active and px_active[0].strip() == "active") or _port_open(6032) or _port_open(6033) or _port_open(6070)
                if px_ok:
                    proxysql_info = {
                        "present": True,
                        "mysql_port": 6033 if _port_open(6033) else 6033,
                        "admin_port": 6032 if _port_open(6032) else 6032,
                        "metrics_port": 6070 if _port_open(6070) else 6070,
                    }

                stdin, stdout, stderr = ssh.exec_command(
                    "systemctl is-active haproxy 2>/dev/null || echo inactive",
                    timeout=5,
                )
                ha_active = (stdout.read().decode("utf-8") or "").strip().splitlines()
                ha_ok = (ha_active and ha_active[0].strip() == "active") or _port_open(9101) or _port_open(8404)
                if ha_ok:
                    haproxy_info = {
                        "present": True,
                        "exporter_port": 9101 if _port_open(9101) else 9101,
                        "stats_port": 8404 if _port_open(8404) else 8404,
                    }

                stdin, stdout, stderr = ssh.exec_command(
                    "systemctl is-active pgbouncer 2>/dev/null || echo inactive",
                    timeout=5,
                )
                pgb_active = (stdout.read().decode("utf-8") or "").strip().splitlines()
                pgb_ok = (pgb_active and pgb_active[0].strip() == "active") or _port_open(6432)
                if pgb_ok:
                    listen_port = 6432
                    stdin, stdout, stderr = ssh.exec_command(
                        "awk -F= '/^[[:space:]]*listen_port/ {gsub(/[[:space:]]/,\"\",$2); print $2; exit}' "
                        "/etc/pgbouncer/pgbouncer.ini 2>/dev/null || true",
                        timeout=5,
                    )
                    raw_port = (stdout.read().decode("utf-8") or "").strip()
                    if raw_port.isdigit():
                        listen_port = int(raw_port)
                    pgbouncer_info = {
                        "present": True,
                        "listen_port": listen_port,
                        "exporter_port": 9127,
                    }
            except Exception as e:
                logger.debug("Infra sidecar probe failed on %s: %s", node_ip, e)

            if not engine:
                if pgbouncer_info:
                    engine = "postgresql"
                    role = "pgbouncer"
                    is_replica = True
                    port = pgbouncer_info.get("listen_port") or 6432
                else:
                    sentinel_info = ClusterDiscoveryService._probe_redis_sentinel(ssh)
                    if sentinel_info:
                        engine = "redis"
                        role = "sentinel"
                        is_replica = False
                        port = sentinel_info.get("port") or 26379
                    else:
                        raise ValueError(f"Could not detect database engine on node {node_ip}")
            
            # Get databases, users, extensions
            databases = []
            users = []
            extensions = []
            
            if engine == 'postgresql' and port and role != "pgbouncer":
                try:
                    # Get databases
                    db_cmd = f"sudo -n -u postgres psql -p {port} -t -c \"SELECT datname FROM pg_database WHERE datistemplate = false;\" 2>/dev/null | tr -d ' ' || echo ''"
                    stdin, stdout, stderr = ssh.exec_command(db_cmd, timeout=5)
                    db_output = stdout.read().decode('utf-8').strip()
                    databases = [db for db in db_output.split('\n') if db] if db_output else []
                    
                    # Get users
                    user_cmd = f"sudo -n -u postgres psql -p {port} -t -c \"SELECT rolname FROM pg_roles WHERE rolcanlogin = true;\" 2>/dev/null | tr -d ' ' || echo ''"
                    stdin, stdout, stderr = ssh.exec_command(user_cmd, timeout=5)
                    user_output = stdout.read().decode('utf-8').strip()
                    users = [u for u in user_output.split('\n') if u] if user_output else []
                    
                    # Get extensions
                    ext_cmd = f"sudo -n -u postgres psql -p {port} -t -c \"SELECT extname FROM pg_extension;\" 2>/dev/null | tr -d ' ' || echo ''"
                    stdin, stdout, stderr = ssh.exec_command(ext_cmd, timeout=5)
                    ext_output = stdout.read().decode('utf-8').strip()
                    extensions = [{"name": e, "version": ""} for e in ext_output.split('\n') if e] if ext_output else []
                except Exception as e:
                    logger.warning(f"Could not fetch databases/users/extensions from {node_ip}: {e}")
            elif engine in ("mysql", "mariadb", "percona") and port:
                try:
                    def _mysql_list(sql: str) -> List[str]:
                        cmd = (
                            f"sudo -n mysql -N -e {repr(sql)} 2>/dev/null || "
                            f"sudo -n mariadb -N -e {repr(sql)} 2>/dev/null || echo ''"
                        )
                        stdin, stdout, stderr = ssh.exec_command(cmd, timeout=8)
                        out = (stdout.read().decode("utf-8") or "").strip()
                        return [x for x in out.split("\n") if x.strip()]

                    databases = _mysql_list(
                        "SELECT schema_name FROM information_schema.schemata "
                        "WHERE schema_name NOT IN ('information_schema','performance_schema','mysql','sys');"
                    )
                    users = _mysql_list(
                        "SELECT DISTINCT user FROM mysql.user WHERE user != '' ORDER BY user LIMIT 50;"
                    )
                except Exception as e:
                    logger.warning(f"Could not fetch MySQL databases/users from {node_ip}: {e}")
            elif engine == "clickhouse":
                try:
                    from urllib.parse import quote as _quote
                    db_sql = (
                        "SELECT name FROM system.databases "
                        "WHERE name NOT IN ('system','INFORMATION_SCHEMA','information_schema') "
                        "FORMAT TabSeparated"
                    )
                    cmd = (
                        f"curl -sf --max-time 5 'http://127.0.0.1:8123/?query={_quote(db_sql)}' "
                        "|| echo ''"
                    )
                    stdin, stdout, stderr = ssh.exec_command(cmd, timeout=8)
                    db_output = (stdout.read().decode("utf-8") or "").strip()
                    databases = [x for x in db_output.split("\n") if x.strip()]
                except Exception as e:
                    logger.warning(f"Could not fetch ClickHouse databases from {node_ip}: {e}")
            elif engine == "mongodb":
                try:
                    db_cmd = (
                        "mongosh --quiet --eval 'db.adminCommand({listDatabases:1}).databases"
                        ".forEach(d=>{ if (![\"admin\",\"local\",\"config\"].includes(d.name)) print(d.name); })' "
                        "2>/dev/null || echo ''"
                    )
                    stdin, stdout, stderr = ssh.exec_command(db_cmd, timeout=8)
                    db_output = (stdout.read().decode("utf-8") or "").strip()
                    databases = [x for x in db_output.split("\n") if x.strip()]
                except Exception as e:
                    logger.warning(f"Could not fetch MongoDB databases from {node_ip}: {e}")

            if patroni_active:
                etcd_info = ClusterDiscoveryService._probe_patroni_etcd(ssh, node_ip)

            ssh.close()

            default_port = 5432
            if engine == "postgresql":
                default_port = 5432
            elif engine in ("mysql", "mariadb", "percona"):
                default_port = 3306
            elif engine in ("redis", "valkey"):
                default_port = 6379
            elif engine == "clickhouse":
                default_port = 9000
            elif engine == "mongodb":
                default_port = 27017
            
            out: Dict[str, Any] = {
                "ip": node_ip,
                "hostname": node_hostname,
                "engine": engine,
                "version": version,
                "port": port or default_port,
                "data_directory": data_directory or "",
                "role": role,
                "is_replica": is_replica,
                "galera": galera,
                "databases": databases,
                "users": users,
                "extensions": extensions,
            }
            if proxysql_info:
                out["proxysql"] = proxysql_info
            if haproxy_info:
                out["haproxy"] = haproxy_info
            if pgbouncer_info:
                out["pgbouncer"] = pgbouncer_info
            if patroni_active:
                out["patroni"] = True
            if etcd_info:
                out["etcd"] = etcd_info
            if sentinel_info:
                out["sentinel"] = sentinel_info
            if engine == "clickhouse":
                out["http_port"] = http_port or 8123
                out["native_port"] = native_port or 9000
            if engine == "mongodb" and repl_set_name:
                out["repl_set_name"] = repl_set_name
            return out
            
        except Exception as e:
            if ssh:
                ssh.close()
            raise ValueError(f"Failed to discover node {node_ip}: {str(e)}")

