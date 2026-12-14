"""
Shared Patroni REST helpers: member↔node matching and URL resolution.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

# Patroni member names are often "{advertise_ip}-{postgres_port}" while member.host may be VPC-private.
_MEMBER_NAME_IPV4 = re.compile(
    r"^(\d{1,3}(?:\.\d{1,3}){3})[-_](\d+)$"
)


def patroni_rest_port(node) -> int:
    port = 8008
    labels = getattr(node, "labels", None) or {}
    if isinstance(labels, dict):
        raw = labels.get("patroni_rest_port") or labels.get("patroni_port")
        if raw is not None:
            try:
                port = int(raw)
            except (TypeError, ValueError):
                pass
    return port


def _norm(s: Optional[str]) -> str:
    if not s:
        return ""
    return str(s).strip().lower()


def ipv4_from_member_name(name: Optional[str]) -> Optional[str]:
    """
    Extract advertise/public IPv4 from Patroni member name when it looks like '1.2.3.4-5432'.
    REST calls from the control plane should use this when member.host is only reachable inside the VPC.
    """
    if not name:
        return None
    m = _MEMBER_NAME_IPV4.match(str(name).strip())
    if not m:
        return None
    return m.group(1)


def node_address_candidates(node) -> List[str]:
    """IPs/hostnames that might appear in Patroni member.host (public, private, etc.)."""
    out: List[str] = []
    for key in ("ip", "hostname", "name"):
        v = getattr(node, key, None)
        if v:
            out.append(_norm(str(v)))
    labels = getattr(node, "labels", None) or {}
    if isinstance(labels, dict):
        for lk in (
            "private_ip",
            "private_ip_address",
            "internal_ip",
            "vpc_ip",
            "patroni_advertise_host",
            "patroni_host",
            "ec2_private_ip",
        ):
            v = labels.get(lk)
            if v:
                out.append(_norm(str(v)))
        pn = labels.get("patroni_name")
        if pn:
            out.append(_norm(str(pn)))
    # dedupe preserving order
    seen = set()
    uniq: List[str] = []
    for x in out:
        if x and x not in seen:
            seen.add(x)
            uniq.append(x)
    return uniq


def patroni_member_matches_node(member: Dict[str, Any], node) -> bool:
    """
    True if Patroni cluster member corresponds to this DB node.
    Matches member.host to node public/private IP and member.name to patroni_name label.
    """
    m_host = _norm(member.get("host"))
    m_name = _norm(member.get("name"))
    if not m_host and not m_name:
        return False

    candidates = node_address_candidates(node)
    if m_host and m_host in candidates:
        return True
    # host might be hostname while we store IP — compare without port
    host_no_port = m_host.split(":")[0] if m_host else ""
    for c in candidates:
        if c and (c == host_no_port or host_no_port == c):
            return True

    if m_name:
        for c in candidates:
            if m_name == c:
                return True
        labels = getattr(node, "labels", None) or {}
        if isinstance(labels, dict) and m_name == _norm(labels.get("patroni_name")):
            return True
        if m_name == _norm(getattr(node, "hostname", None)):
            return True
        if m_name == _norm(getattr(node, "ip", None)):
            return True

    # Name pattern "public_ip-postgres_port" (common Patroni naming) ↔ node.ip
    raw_name = member.get("name")
    embed = ipv4_from_member_name(raw_name)
    if embed:
        en = _norm(embed)
        for c in candidates:
            if en == c:
                return True

    return False


def resolve_patroni_http_host_port(member: Dict[str, Any], nodes: List[Any]) -> Tuple[Optional[str], int]:
    """
    (host, port) for Patroni REST as seen from the control plane.
    Prefer the DB node's public address when Patroni reports a VPC-private member.host.
    """
    for n in nodes:
        if patroni_member_matches_node(member, n):
            p = patroni_rest_port(n)
            h = getattr(n, "ip", None) or getattr(n, "hostname", None)
            if h:
                return str(h), p
    embed = ipv4_from_member_name(member.get("name"))
    if embed:
        en = _norm(embed)
        for n in nodes:
            nip = _norm(getattr(n, "ip", None) or "")
            nh = _norm(getattr(n, "hostname", None) or "")
            if en == nip or en == nh:
                return embed, patroni_rest_port(n)
        return embed, 8008
    mh = member.get("host")
    if mh:
        host_only = str(mh).split(":")[0]
        return host_only, 8008
    return None, 8008


def find_node_for_patroni_member(
    member: Dict[str, Any], nodes: List[Any]
) -> Tuple[Optional[Any], Optional[str]]:
    """Return (node, reason) for first SQLAlchemy Node matching this Patroni member."""
    for node in nodes:
        if patroni_member_matches_node(member, node):
            mh = member.get("host")
            reason = "host"
            labels = getattr(node, "labels", None) or {}
            adv = ipv4_from_member_name(member.get("name"))
            if isinstance(labels, dict) and _norm(mh) == _norm(labels.get("private_ip") or labels.get("internal_ip")):
                reason = "private_ip_label"
            elif _norm(member.get("name")) == _norm(getattr(node, "hostname", None)):
                reason = "member_name_hostname"
            elif _norm(member.get("name")) == _norm((labels or {}).get("patroni_name")):
                reason = "patroni_name_label"
            elif adv and _norm(adv) == _norm(getattr(node, "ip", None)):
                reason = "member_name_advertise_ip"
            return node, reason
    return None, None


def attach_matched_nodes_to_members(
    members: List[Dict[str, Any]], db_nodes: List[Any]
) -> List[Dict[str, Any]]:
    """Return members list with matched_node_id, matched_node_ip, match_reason per member."""
    enriched = []
    for m in members:
        row = dict(m)
        node, reason = find_node_for_patroni_member(m, db_nodes)
        if node:
            row["matched_node_id"] = str(node.id)
            row["matched_node_ip"] = node.ip
            row["match_reason"] = reason
        else:
            row["matched_node_id"] = None
            row["matched_node_ip"] = None
            row["match_reason"] = None
        enriched.append(row)
    return enriched
