"""Per-organization product license features + AI token quota (synced from Tenant Admin)."""
from __future__ import annotations

import json
import logging
from typing import Any, List, Optional, Tuple

from fastapi import HTTPException
from sqlalchemy.orm import Session

from .. import models

logger = logging.getLogger(__name__)

ALL_FEATURE_IDS = (
    "ai",
    "backup",
    "monitoring",
    "import_cluster",
    "tuning",
)


def parse_license_features(raw: Any) -> Optional[List[str]]:
    """None = all features; list (possibly empty) = allowlist."""
    if raw is None:
        return None
    if isinstance(raw, str):
        s = raw.strip()
        if not s:
            return None
        try:
            raw = json.loads(s)
        except json.JSONDecodeError:
            raw = [x.strip() for x in s.split(",") if x.strip()]
    if not isinstance(raw, (list, tuple)):
        return None
    out: List[str] = []
    for item in raw:
        key = str(item or "").strip().lower()
        if key in ALL_FEATURE_IDS and key not in out:
            out.append(key)
    return out


def feature_allowed(org: Optional[models.Organization], feature_id: str) -> bool:
    """None features on org = all allowed."""
    if org is None:
        return True
    features = parse_license_features(getattr(org, "license_features", None))
    if features is None:
        return True
    return feature_id in features


def ai_quota_ok(org: Optional[models.Organization]) -> bool:
    """True if unlimited (null limit) or tokens_used < token_limit."""
    if org is None:
        return True
    limit = getattr(org, "token_limit", None)
    if limit is None:
        return True
    used = int(getattr(org, "tokens_used", 0) or 0)
    return used < int(limit)


def organization_for_cluster(db: Session, cluster_id: str) -> Optional[models.Organization]:
    cluster = db.query(models.Cluster).filter(models.Cluster.id == cluster_id).first()
    if not cluster or not cluster.project_id:
        return None
    project = db.query(models.Project).filter(models.Project.id == cluster.project_id).first()
    if not project:
        return None
    return (
        db.query(models.Organization)
        .filter(models.Organization.id == project.organization_id)
        .first()
    )


def require_feature(
    org: Optional[models.Organization],
    feature_id: str,
    *,
    detail: Optional[str] = None,
) -> None:
    if feature_allowed(org, feature_id):
        return
    raise HTTPException(
        status_code=403,
        detail=detail
        or (
            f"Feature '{feature_id}' is not enabled for this tenant. "
            "Ask a Tenant Admin to enable it on the license."
        ),
    )


def require_ai_access(
    db: Session,
    *,
    cluster_id: Optional[str] = None,
    organization_id: Optional[str] = None,
) -> Optional[models.Organization]:
    """
    Enforce license feature `ai` + remaining AI token quota.
    Returns the organization (may be None when tenancy is loose / no org bound).
    """
    org: Optional[models.Organization] = None
    if organization_id:
        org = (
            db.query(models.Organization)
            .filter(models.Organization.id == organization_id)
            .first()
        )
    elif cluster_id:
        org = organization_for_cluster(db, cluster_id)

    if org is None:
        return None

    require_feature(
        org,
        "ai",
        detail=(
            "AI Assistant is not enabled for this tenant. "
            "Ask a Tenant Admin to enable the 'ai' license feature."
        ),
    )
    if not ai_quota_ok(org):
        limit = getattr(org, "token_limit", None)
        used = int(getattr(org, "tokens_used", 0) or 0)
        raise HTTPException(
            status_code=403,
            detail=(
                f"AI token quota exhausted ({used}/{limit}). "
                "Ask a Tenant Admin to raise the AI token limit."
            ),
        )
    return org


def tokens_from_usage(usage: Any, *, default: int = 1500) -> int:
    """Extract total tokens from OpenRouter-style usage dict."""
    if isinstance(usage, dict):
        for key in ("total_tokens", "totalTokens"):
            if usage.get(key) is not None:
                try:
                    return max(0, int(usage[key]))
                except (TypeError, ValueError):
                    pass
        prompt = usage.get("prompt_tokens") or usage.get("promptTokens") or 0
        completion = usage.get("completion_tokens") or usage.get("completionTokens") or 0
        try:
            total = int(prompt) + int(completion)
            if total > 0:
                return total
        except (TypeError, ValueError):
            pass
    return default


def consume_ai_tokens(
    db: Session,
    org: Optional[models.Organization],
    tokens: int,
) -> None:
    if org is None or tokens <= 0:
        return
    try:
        current = int(getattr(org, "tokens_used", 0) or 0)
        org.tokens_used = current + int(tokens)
        db.add(org)
        db.commit()
        db.refresh(org)
    except Exception as e:
        logger.warning("Failed to increment AI tokens_used for org %s: %s", getattr(org, "id", None), e)
        try:
            db.rollback()
        except Exception:
            pass


def license_snapshot(org: Optional[models.Organization]) -> dict:
    """Fields for company profile / FE feature gating."""
    if org is None:
        return {
            "license_key": None,
            "license_features": None,
            "token_limit": None,
            "tokens_used": 0,
            "ai_token_limit": None,
            "ai_tokens_used": 0,
            "features_enabled": {fid: True for fid in ALL_FEATURE_IDS},
            "ai_allowed": True,
        }
    features = parse_license_features(getattr(org, "license_features", None))
    limit = getattr(org, "token_limit", None)
    used = int(getattr(org, "tokens_used", 0) or 0)
    enabled = {fid: feature_allowed(org, fid) for fid in ALL_FEATURE_IDS}
    return {
        "license_key": getattr(org, "license_key", None),
        "license_features": features,
        "token_limit": limit,
        "tokens_used": used,
        "ai_token_limit": limit,
        "ai_tokens_used": used,
        "features_enabled": enabled,
        "ai_allowed": bool(enabled.get("ai")) and ai_quota_ok(org),
    }
