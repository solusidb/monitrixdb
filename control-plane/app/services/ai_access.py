"""Convenience wrappers for AI license + quota checks at API entry points."""
from __future__ import annotations

from typing import Any, Optional

from sqlalchemy.orm import Session

from .. import models
from .tenant_license import consume_ai_tokens, require_ai_access, tokens_from_usage


def gate_ai(db: Session, cluster_id: str) -> Optional[models.Organization]:
    """Call after is_ai_enabled(); raises 403 if feature/quota blocked."""
    return require_ai_access(db, cluster_id=cluster_id)


def record_ai_usage(
    db: Session,
    org: Optional[models.Organization],
    result: Any,
    *,
    default_tokens: int = 1500,
) -> None:
    """Increment org AI tokens from an AI service result dict (skips if missing/failed)."""
    if org is None or not isinstance(result, dict):
        return
    if result.get("success") is False:
        return
    usage = result.get("usage")
    consume_ai_tokens(db, org, tokens_from_usage(usage, default=default_tokens))
