"""
Patroni cluster operations and replication dashboard (PostgreSQL).
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ..database import SessionLocal
from ..models import Cluster, Node
from ..services.patroni_helpers import (
    attach_matched_nodes_to_members,
    patroni_rest_port,
    resolve_patroni_http_host_port,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/clusters/{cluster_id}/patroni", tags=["patroni"])


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _pg_nodes(cluster: Cluster) -> List[Node]:
    return [
        n
        for n in (cluster.nodes or [])
        if (n.role or "").lower() in ("primary", "replica", "leader", "standby", "master", "sync_standby")
    ]


async def _try_get_cluster(
    nodes: List[Node], timeout: float = 10.0
) -> Tuple[Optional[str], Optional[Dict[str, Any]], Optional[Node]]:
    """First reachable Patroni GET /cluster; returns (base_url, json, node used)."""
    async with httpx.AsyncClient(timeout=timeout) as client:
        for node in nodes:
            ip = node.ip or node.hostname
            if not ip:
                continue
            port = patroni_rest_port(node)
            base = f"http://{ip}:{port}"
            try:
                r = await client.get(f"{base}/cluster")
                if r.status_code == 200:
                    return base, r.json(), node
            except Exception as e:
                logger.debug("Patroni /cluster unreachable at %s: %s", base, e)
    return None, None, None


async def _try_get_json(url: str, timeout: float = 8.0) -> Optional[Dict[str, Any]]:
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            r = await client.get(url)
            if r.status_code == 200:
                return r.json()
    except Exception as e:
        logger.debug("GET %s failed: %s", url, e)
    return None


def _rpo_hint(member: Dict[str, Any], sync_state: Optional[str]) -> str:
    role = (member.get("role") or "").lower()
    if role == "leader":
        return "—"
    if role in ("sync_standby", "quorum_standby") or (sync_state or "").lower() in ("sync", "quorum"):
        return "RPO (committed transactions): ~0 while synchronous replication is healthy"
    lag = member.get("lag")
    if isinstance(lag, (int, float)) and lag >= 0:
        return f"Async replica: ~{lag} bytes WAL behind primary (uncommitted window varies)"
    return "See lag/receive_lsn in member row; configure synchronous_standby_names for stricter RPO"


def _sync_state_for_member(
    leader_patroni: Optional[Dict[str, Any]], member_name: str
) -> Optional[str]:
    if not leader_patroni or not member_name:
        return None
    reps = leader_patroni.get("replication") or []
    if not isinstance(reps, list):
        return None
    mn = member_name.strip().lower()
    for row in reps:
        if not isinstance(row, dict):
            continue
        app = (row.get("application_name") or "").strip().lower()
        if app == mn:
            ss = row.get("sync_state")
            if ss is not None and str(ss).strip():
                return str(ss).strip().lower()
    return None


@router.get("/dashboard")
async def get_patroni_dashboard(
    cluster_id: str,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Single view: cluster topology, lag/LSN, pause mode, pending_restart, sync vs async, RPO hints."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    eng = (cluster.engine or "").lower()
    if "postgres" not in eng and "timescale" not in eng:
        raise HTTPException(status_code=400, detail="Patroni dashboard is for PostgreSQL clusters")

    nodes = _pg_nodes(cluster)
    if not nodes:
        raise HTTPException(status_code=400, detail="No database nodes in cluster")

    base, cluster_doc, _ = await _try_get_cluster(nodes)
    if not cluster_doc:
        raise HTTPException(
            status_code=502,
            detail="Cannot reach Patroni /cluster on any node (check Patroni REST port 8008 and network)",
        )

    members_raw = cluster_doc.get("members") or []
    if not isinstance(members_raw, list):
        members_raw = []

    enriched_members = attach_matched_nodes_to_members(members_raw, list(nodes))

    # Config (pause flag lives in dynamic config)
    pause_flag: Optional[bool] = None
    max_lag_failover: Optional[Any] = None
    sync_mode_hint: Optional[str] = None
    if base:
        cfg = await _try_get_json(f"{base}/config")
        if isinstance(cfg, dict):
            pause_flag = cfg.get("pause")
            pgc = cfg.get("postgresql") or {}
            if isinstance(pgc, dict):
                params = pgc.get("parameters") or {}
                if isinstance(params, dict):
                    ssn = params.get("synchronous_standby_names")
                    if ssn:
                        sync_mode_hint = f"synchronous_standby_names is set ({str(ssn)[:120]}…)" if len(str(ssn)) > 120 else f"synchronous_standby_names={ssn}"
            max_lag_failover = cfg.get("maximum_lag_on_failover")

    # Leader Patroni detail for replication sync_state map (use reachable host, not VPC-private member.host)
    leader_patroni: Optional[Dict[str, Any]] = None
    for m in members_raw:
        if (m.get("role") or "").lower() == "leader":
            http_host, prt = resolve_patroni_http_host_port(m, nodes)
            if http_host:
                leader_patroni = await _try_get_json(f"http://{http_host}:{prt}/patroni")
            break

    rows: List[Dict[str, Any]] = []
    for em in enriched_members:
        name = em.get("name") or ""
        host = em.get("host")
        role = em.get("role")
        st = _sync_state_for_member(leader_patroni, name)
        detail: Optional[Dict[str, Any]] = None
        http_host, prt = resolve_patroni_http_host_port(em, nodes)
        if http_host:
            detail = await _try_get_json(f"http://{http_host}:{prt}/patroni")

        pending_restart = None
        pending_reason = None
        timeline = em.get("timeline")
        if isinstance(detail, dict):
            pending_restart = detail.get("pending_restart")
            pending_reason = detail.get("pending_restart_reason")
            if timeline is None:
                timeline = detail.get("timeline")

        rows.append(
            {
                "name": name,
                "host": host,
                "port": em.get("port"),
                "role": role,
                "state": em.get("state"),
                "timeline": timeline,
                "lag": em.get("lag"),
                "receive_lag": em.get("receive_lag"),
                "replay_lag": em.get("replay_lag"),
                "receive_lsn": em.get("receive_lsn"),
                "replay_lsn": em.get("replay_lsn"),
                "lsn": em.get("lsn"),
                "matched_node_id": em.get("matched_node_id"),
                "matched_node_ip": em.get("matched_node_ip"),
                "match_reason": em.get("match_reason"),
                "pending_restart": pending_restart,
                "pending_restart_reason": pending_reason,
                "sync_replication": st
                or (
                    "sync"
                    if (role or "").lower() in ("sync_standby", "quorum_standby")
                    else (
                        "async"
                        if (role or "").lower() == "replica"
                        else None
                    )
                ),
                "rpo_hint": _rpo_hint(em, st),
                "patroni_detail_unavailable": detail is None,
            }
        )

    return {
        "cluster_id": str(cluster.id),
        "cluster_name": cluster.name,
        "scope": cluster_doc.get("scope"),
        "pause": pause_flag,
        "synchronous_mode_hint": sync_mode_hint,
        "maximum_lag_on_failover": max_lag_failover,
        "scheduled_switchover": cluster_doc.get("scheduled_switchover"),
        "members": rows,
        "history_endpoint": f"{base}/history" if base else None,
    }


class PauseBody(BaseModel):
    paused: bool = Field(..., description="true = pause Patroni management, false = resume")


@router.patch("/pause")
async def set_patroni_pause(
    cluster_id: str,
    body: PauseBody,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """PATCH dynamic config pause flag (same as patronictl pause/resume)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    if "postgres" not in (cluster.engine or "").lower():
        raise HTTPException(status_code=400, detail="PostgreSQL only")

    base, cluster_doc, _ = await _try_get_cluster(_pg_nodes(cluster))
    if not base:
        raise HTTPException(status_code=502, detail="Cannot reach Patroni API")

    payload = {"pause": body.paused}
    async with httpx.AsyncClient(timeout=15.0) as client:
        r = await client.patch(f"{base}/config", json=payload)
        if r.status_code not in (200, 202):
            raise HTTPException(status_code=502, detail=f"Patroni PATCH /config: {r.status_code} {r.text}")
        try:
            raw = r.json() if r.content else {}
        except Exception:
            raw = {"text": r.text[:500]}
    return {"ok": True, "paused": body.paused, "raw": raw}


class ReinitBody(BaseModel):
    member_name: str = Field(..., description="Patroni member name (see /dashboard)")
    force: bool = Field(False, description="Set true if Patroni asks for force reinit")


@router.post("/reinitialize")
async def patroni_reinitialize(
    cluster_id: str,
    body: ReinitBody,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """POST /reinitialize on the replica's Patroni (same as patronictl reinit)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    nodes = _pg_nodes(cluster)
    _, cluster_doc, _ = await _try_get_cluster(nodes)
    if not cluster_doc:
        raise HTTPException(status_code=502, detail="Cannot reach Patroni")

    target_member = None
    for m in cluster_doc.get("members") or []:
        if (m.get("name") or "") == body.member_name:
            target_member = m
            break
    if not target_member:
        raise HTTPException(status_code=404, detail=f"Member {body.member_name} not found in Patroni cluster")

    if (target_member.get("role") or "").lower() == "leader":
        raise HTTPException(status_code=400, detail="Cannot reinitialize the leader")

    http_host, port = resolve_patroni_http_host_port(target_member, nodes)
    if not http_host:
        raise HTTPException(status_code=400, detail="Cannot resolve reachable host for Patroni member")

    url = f"http://{http_host}:{port}/reinitialize"
    req_body: Dict[str, Any] = {}
    if body.force:
        req_body["force"] = True

    async with httpx.AsyncClient(timeout=60.0) as client:
        r = await client.post(url, json=req_body or None)
        text = r.text
        if r.status_code not in (200, 202):
            raise HTTPException(status_code=502, detail=f"Patroni reinitialize: {r.status_code} {text[:500]}")
    return {"ok": True, "member": body.member_name, "response": text[:2000]}


class RestartBody(BaseModel):
    member_name: str = Field(..., description="Patroni member name")
    restart_pending_only: bool = Field(
        False, description="If true, only restart when pending_restart (Patroni flag)"
    )


@router.post("/restart")
async def patroni_restart(
    cluster_id: str,
    body: RestartBody,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """POST /restart on a member (PostgreSQL restart via Patroni)."""
    cluster = db.query(Cluster).filter(Cluster.id == cluster_id).first()
    if not cluster:
        raise HTTPException(status_code=404, detail="Cluster not found")
    nodes = _pg_nodes(cluster)
    _, cluster_doc, _ = await _try_get_cluster(nodes)
    if not cluster_doc:
        raise HTTPException(status_code=502, detail="Cannot reach Patroni")

    target_member = None
    for m in cluster_doc.get("members") or []:
        if (m.get("name") or "") == body.member_name:
            target_member = m
            break
    if not target_member:
        raise HTTPException(status_code=404, detail=f"Member {body.member_name} not found")

    http_host, port = resolve_patroni_http_host_port(target_member, nodes)
    if not http_host:
        raise HTTPException(status_code=400, detail="Cannot resolve reachable host for Patroni member")

    req_body: Dict[str, Any] = {}
    if body.restart_pending_only:
        req_body["restart_pending"] = True

    async with httpx.AsyncClient(timeout=120.0) as client:
        r = await client.post(f"http://{http_host}:{port}/restart", json=req_body if req_body else {})
        text = r.text
        if r.status_code not in (200, 202):
            raise HTTPException(status_code=502, detail=f"Patroni restart: {r.status_code} {text[:500]}")
    return {"ok": True, "member": body.member_name, "response": text[:2000]}
