"""
Celery task to propagate Patroni REST API (RPC) token to cluster nodes.
"""
from __future__ import annotations

import logging
import shlex
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..celery_app import celery_app
from ..database import SessionLocal
from ..models import Cluster, Job, Node
from .backup import _prepare_ssh_connection, _build_ssh_command

logger = logging.getLogger(__name__)

PATRONI_CONFIG_CANDIDATES = (
    "/etc/patroni/patroni.yml",
    "/etc/patroni.yml",
)


def _get_ssh_config(db: Session, cluster: Cluster, payload: Dict[str, Any]) -> Dict[str, Any]:
    return _prepare_ssh_connection(cluster, db, payload or {})


def _patroni_nodes(db: Session, cluster: Cluster) -> List[Node]:
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    selected: List[Node] = []
    for node in nodes:
        role = (node.role or "").lower()
        if role in ("primary", "replica", "leader", "standby", "master", "slave", ""):
            if node.ip or node.hostname:
                selected.append(node)
    return selected


def _build_remote_update_script(new_token: str, username: str = "patroni") -> str:
    """Update Patroni restapi.authentication on the node and reload Patroni."""
    token_q = shlex.quote(new_token)
    user_q = shlex.quote(username)
    configs = " ".join(shlex.quote(p) for p in PATRONI_CONFIG_CANDIDATES)
    return f"""
set -euo pipefail
NEW_TOKEN={token_q}
RPC_USER={user_q}
CONFIG=""
for candidate in {configs}; do
  if [ -f "$candidate" ]; then
    CONFIG="$candidate"
    break
  fi
done
if [ -z "$CONFIG" ]; then
  echo "PATRONI_CONFIG_NOT_FOUND"
  exit 2
fi
python3 - "$CONFIG" "$RPC_USER" "$NEW_TOKEN" <<'PY'
import sys
from pathlib import Path

path = Path(sys.argv[1])
username = sys.argv[2]
password = sys.argv[3]
text = path.read_text()
try:
    import yaml
except ImportError:
    yaml = None

if yaml is not None:
    data = yaml.safe_load(text) or {{}}
    if not isinstance(data, dict):
        raise SystemExit("invalid patroni config structure")
    restapi = data.setdefault("restapi", {{}})
    if not isinstance(restapi, dict):
        restapi = {{}}
        data["restapi"] = restapi
    restapi["authentication"] = {{"username": username, "password": password}}
    path.write_text(yaml.safe_dump(data, default_flow_style=False, sort_keys=False))
else:
    # Minimal fallback without PyYAML: rewrite authentication block under restapi
    lines = text.splitlines()
    out = []
    i = 0
    in_restapi = False
    restapi_indent = None
    replaced = False
    while i < len(lines):
        line = lines[i]
        stripped = line.lstrip()
        indent = len(line) - len(stripped)
        if stripped.startswith("restapi:"):
            in_restapi = True
            restapi_indent = indent
            out.append(line)
            i += 1
            continue
        if in_restapi:
            if stripped and restapi_indent is not None and indent <= restapi_indent and not stripped.startswith("#"):
                if not replaced:
                    pad = " " * ((restapi_indent or 0) + 2)
                    out.append(f"{{pad}}authentication:")
                    out.append(f"{{pad}}  username: {{username}}")
                    out.append(f"{{pad}}  password: {{password}}")
                    replaced = True
                in_restapi = False
                out.append(line)
                i += 1
                continue
            if stripped.startswith("authentication:"):
                # Skip existing authentication block
                i += 1
                while i < len(lines):
                    nxt = lines[i]
                    nstrip = nxt.lstrip()
                    nindent = len(nxt) - len(nstrip)
                    if nstrip and nindent <= indent and not nstrip.startswith("#"):
                        break
                    i += 1
                pad = " " * indent
                out.append(f"{{pad}}authentication:")
                out.append(f"{{pad}}  username: {{username}}")
                out.append(f"{{pad}}  password: {{password}}")
                replaced = True
                continue
        out.append(line)
        i += 1
    if in_restapi and not replaced:
        pad = " " * ((restapi_indent or 0) + 2)
        out.append(f"{{pad}}authentication:")
        out.append(f"{{pad}}  username: {{username}}")
        out.append(f"{{pad}}  password: {{password}}")
    path.write_text("\\n".join(out) + "\\n")
print(f"UPDATED:{{path}}")
PY

# Prefer reload; fall back to restart for common unit names
if systemctl list-unit-files 2>/dev/null | grep -q '^patroni'; then
  sudo systemctl reload patroni 2>/dev/null || sudo systemctl restart patroni
elif systemctl list-unit-files 2>/dev/null | grep -q '^patroni@'; then
  sudo systemctl reload 'patroni@*' 2>/dev/null || sudo systemctl restart 'patroni@*' || true
else
  # Try to SIGHUP the patroni process if systemd unit naming differs
  sudo pkill -HUP -f '[p]atroni ' 2>/dev/null || sudo systemctl restart patroni || true
fi
echo "RPC_TOKEN_PROPAGATED"
"""


@celery_app.task(name="tasks.rpc_token.propagate_rpc_token")
def propagate_rpc_token(job_id: str) -> str:
    """Propagate new Patroni REST API token to all cluster nodes."""
    db: Session = SessionLocal()
    job: Optional[Job] = None
    try:
        job = db.query(Job).filter(Job.id == job_id).one()
        job.status = "running"
        job.started_at = datetime.now(timezone.utc)
        db.commit()

        cluster = db.query(Cluster).filter(Cluster.id == job.cluster_id).first()
        if not cluster:
            raise ValueError(f"Cluster {job.cluster_id} not found")

        payload = job.payload or {}
        new_token = (payload.get("new_token") or "").strip()
        if len(new_token) < 8:
            raise ValueError("RPC token must be at least 8 characters long")

        engine = (cluster.engine or "").lower()
        if "postgres" not in engine and engine not in ("postgresql", "pgsql", "patroni", "pgedge"):
            # Still allow if nodes look like Patroni cluster (labels)
            labels = cluster.labels if isinstance(cluster.labels, dict) else {}
            if not labels.get("patroni") and "mysql" in engine:
                raise ValueError(
                    f"RPC token propagation is supported for Patroni/PostgreSQL clusters; "
                    f"engine '{cluster.engine}' is not supported"
                )

        nodes = _patroni_nodes(db, cluster)
        if not nodes:
            raise ValueError("No cluster nodes found to propagate RPC token")

        ssh_config = _get_ssh_config(db, cluster, payload)
        username = "patroni"
        if isinstance(cluster.labels, dict):
            username = cluster.labels.get("rpc_username") or cluster.labels.get("patroni_restapi_username") or username

        results: List[Dict[str, Any]] = []
        failures: List[str] = []
        script = _build_remote_update_script(new_token, username=username)

        for node in nodes:
            host = node.ip or node.hostname
            node_label = f"{host} ({node.role or 'unknown'})"
            try:
                cmd = _build_ssh_command(host, ssh_config, ["bash", "-lc", shlex.quote(script)])
                import subprocess

                completed = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
                stdout = (completed.stdout or "").strip()
                stderr = (completed.stderr or "").strip()
                ok = completed.returncode == 0 and "RPC_TOKEN_PROPAGATED" in stdout
                results.append(
                    {
                        "node_id": str(node.id),
                        "host": host,
                        "role": node.role,
                        "status": "succeeded" if ok else "failed",
                        "stdout": stdout[-2000:],
                        "stderr": stderr[-2000:],
                        "returncode": completed.returncode,
                    }
                )
                if not ok:
                    failures.append(f"{node_label}: {stderr or stdout or f'exit {completed.returncode}'}")
            except Exception as exc:  # pragma: no cover
                logger.exception("RPC token propagate failed on %s", host)
                results.append(
                    {
                        "node_id": str(node.id),
                        "host": host,
                        "role": node.role,
                        "status": "failed",
                        "error": str(exc),
                    }
                )
                failures.append(f"{node_label}: {exc}")

        job.payload = {**(payload or {}), "propagation_results": results}
        from sqlalchemy.orm.attributes import flag_modified

        flag_modified(job, "payload")

        if failures:
            job.status = "failed"
            job.error_message = "; ".join(failures)[:2000]
        else:
            job.status = "succeeded"
            # Keep labels in sync with what was propagated
            labels = dict(cluster.labels or {}) if isinstance(cluster.labels, dict) else {}
            labels["rpc_token"] = new_token
            labels["rpc_username"] = username
            labels["rpc_token_propagated_at"] = datetime.now(timezone.utc).isoformat()
            cluster.labels = labels
            flag_modified(cluster, "labels")

        job.completed_at = datetime.now(timezone.utc)
        db.commit()
        return job.id
    except Exception as exc:
        db.rollback()
        if job is not None:
            job.status = "failed"
            job.error_message = str(exc)
            job.completed_at = datetime.now(timezone.utc)
            db.commit()
        logger.error("propagate_rpc_token failed for job %s: %s", job_id, exc, exc_info=True)
        raise
    finally:
        db.close()
