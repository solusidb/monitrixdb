"""
HAProxy configuration management API.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services import haproxy_config as hap

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters", tags=["haproxy"])

try:
    import paramiko  # noqa: F401
    PARAMIKO_AVAILABLE = True
except ImportError:
    PARAMIKO_AVAILABLE = False


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _resolve_cluster_ssh_config(cluster: Cluster, db: Session) -> Dict[str, Any]:
    # Lazy import to avoid circular import with clusters router
    from ..routers.clusters import _resolve_cluster_ssh_config as _resolve
    return _resolve(cluster, db)


class HaproxyConfigUpdateRequest(BaseModel):
    content: str = Field(..., min_length=20, description="Full haproxy.cfg contents")
    reload: bool = True
    dry_run: bool = False


class HaproxyValidateRequest(BaseModel):
    content: str = Field(..., min_length=20)


class HaproxyApplySuggestionRequest(BaseModel):
    template_id: Optional[str] = None
    reload: bool = True


def _get_cluster(db: Session, cluster_id: str) -> Cluster:
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).one_or_none()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    return cluster


def _require_ssh(cluster: Cluster, db: Session) -> Dict[str, Any]:
    if not PARAMIKO_AVAILABLE:
        raise HTTPException(status_code=503, detail="SSH (paramiko) is not available on the control-plane")
    ssh_config = _resolve_cluster_ssh_config(cluster, db)
    if not ssh_config.get("user"):
        raise HTTPException(status_code=400, detail="SSH configuration not available for this cluster")
    return ssh_config


def _lb_context(db: Session, cluster: Cluster):
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    host = hap.resolve_haproxy_host(cluster, nodes)
    if not host:
        raise HTTPException(
            status_code=404,
            detail="No HAProxy / load balancer endpoint found for this cluster. Add a load balancer first.",
        )
    kind, backends, listen_port = hap._cluster_db_backends(cluster, nodes)
    return host, kind, backends, listen_port, nodes


@router.get("/{cluster_id}/haproxy/config")
def get_haproxy_config(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Read current HAProxy config from the LB host."""
    cluster = _get_cluster(db, cluster_id)
    ssh_config = _require_ssh(cluster, db)
    host, kind, backends, listen_port, _ = _lb_context(db, cluster)

    client = None
    try:
        client = hap.ssh_connect(ssh_config, host)
        data = hap.read_haproxy_config(client)
        labels = cluster.labels if isinstance(cluster.labels, dict) else {}
        lb_info = labels.get("haproxy") or labels.get("load_balancer") or {}
        stats_port = 8404
        if isinstance(lb_info, dict) and lb_info.get("stats_port"):
            try:
                stats_port = int(lb_info["stats_port"])
            except (TypeError, ValueError):
                pass
        return {
            "cluster_id": str(cluster.id),
            "host": host,
            "kind": kind,
            "backends": backends,
            "listen_port": listen_port,
            "stats_port": stats_port,
            "stats_url": f"http://{host}:{stats_port}/stats",
            **data,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to read HAProxy config: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to read HAProxy config: {e}")
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


@router.put("/{cluster_id}/haproxy/config")
def update_haproxy_config(
    cluster_id: str,
    req: HaproxyConfigUpdateRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Validate and optionally write + reload HAProxy config on the LB host."""
    cluster = _get_cluster(db, cluster_id)
    ssh_config = _require_ssh(cluster, db)
    host, kind, backends, listen_port, _ = _lb_context(db, cluster)

    client = None
    try:
        client = hap.ssh_connect(ssh_config, host)
        if req.dry_run:
            validation = hap.validate_haproxy_config(client, req.content)
            return {
                "success": validation["ok"],
                "dry_run": True,
                "host": host,
                "validation": validation,
            }
        result = hap.write_haproxy_config(client, req.content, reload=req.reload)
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error") or "Failed to update HAProxy config")
        return {
            "host": host,
            "kind": kind,
            "backends": backends,
            "listen_port": listen_port,
            **result,
        }
    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to update HAProxy config: %s", e, exc_info=True)
        raise HTTPException(status_code=500, detail=f"Failed to update HAProxy config: {e}")
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


@router.post("/{cluster_id}/haproxy/config/validate")
def validate_haproxy_config(
    cluster_id: str,
    req: HaproxyValidateRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    cluster = _get_cluster(db, cluster_id)
    ssh_config = _require_ssh(cluster, db)
    host, *_ = _lb_context(db, cluster)
    client = None
    try:
        client = hap.ssh_connect(ssh_config, host)
        validation = hap.validate_haproxy_config(client, req.content)
        return {"host": host, **validation}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Validation failed: {e}")
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


@router.get("/{cluster_id}/haproxy/config/suggestions")
def haproxy_config_suggestions(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    """Return best-practice HAProxy templates tailored to this cluster."""
    cluster = _get_cluster(db, cluster_id)
    nodes = db.query(Node).filter(Node.cluster_id == cluster.id).all()
    host = hap.resolve_haproxy_host(cluster, nodes)
    kind, backends, listen_port = hap._cluster_db_backends(cluster, nodes)
    primary = hap.build_best_practice_config(kind, backends, listen_port)
    templates = [primary]
    # Also offer the sibling template for comparison when useful
    if kind in ("galera", "mysql"):
        templates.append(
            hap.build_best_practice_config(
                "galera" if kind == "mysql" else "mysql",
                backends,
                listen_port,
            )
        )
    else:
        templates.append(hap.build_best_practice_config("galera", backends or [], 3306))

    # Deduplicate by id
    seen = set()
    unique = []
    for t in templates:
        if t["id"] in seen:
            continue
        seen.add(t["id"])
        unique.append(t)

    return {
        "cluster_id": str(cluster.id),
        "host": host,
        "detected_kind": kind,
        "backends": backends,
        "templates": unique,
        "recommended_id": primary["id"],
    }


@router.post("/{cluster_id}/haproxy/config/apply-suggestion")
def apply_haproxy_suggestion(
    cluster_id: str,
    req: HaproxyApplySuggestionRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Apply the recommended (or selected) best-practice template to the LB host."""
    cluster = _get_cluster(db, cluster_id)
    ssh_config = _require_ssh(cluster, db)
    host, kind, backends, listen_port, _ = _lb_context(db, cluster)

    suggestions = haproxy_config_suggestions(cluster_id, db)
    templates = {t["id"]: t for t in suggestions["templates"]}
    template_id = req.template_id or suggestions["recommended_id"]
    template = templates.get(template_id)
    if not template:
        # fallback rebuild
        template = hap.build_best_practice_config(kind, backends, listen_port)

    client = None
    try:
        client = hap.ssh_connect(ssh_config, host)
        result = hap.write_haproxy_config(client, template["content"], reload=req.reload)
        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error") or "Failed to apply suggestion")
        return {
            "host": host,
            "template_id": template["id"],
            "title": template["title"],
            "notes": template.get("notes") or [],
            **result,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to apply suggestion: {e}")
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass


@router.post("/{cluster_id}/haproxy/reload")
def reload_haproxy_service(cluster_id: str, db: Session = Depends(get_db)) -> Dict[str, Any]:
    cluster = _get_cluster(db, cluster_id)
    ssh_config = _require_ssh(cluster, db)
    host, *_ = _lb_context(db, cluster)
    client = None
    try:
        client = hap.ssh_connect(ssh_config, host)
        result = hap.reload_haproxy(client)
        if not result.get("ok"):
            raise HTTPException(status_code=400, detail=result.get("message") or "Reload failed")
        return {"host": host, **result}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Reload failed: {e}")
    finally:
        if client:
            try:
                client.close()
            except Exception:
                pass
