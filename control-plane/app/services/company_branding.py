"""Resolve company display name for UI-facing artifacts (reports, notifications)."""
from __future__ import annotations

from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

DEFAULT_PRODUCT = "MonitrixDB"
DEFAULT_PRODUCT_DOT = "MonitrixDB"


def get_company_brand(db: Optional[Session] = None) -> Dict[str, Any]:
    """Return branding fields from the primary organization, with product fallbacks."""
    brand = {
        "name": DEFAULT_PRODUCT,
        "product": DEFAULT_PRODUCT,
        "product_dot": DEFAULT_PRODUCT_DOT,
        "support_email": None,
        "logo_url": None,
        "country": None,
    }
    if db is None:
        return brand
    try:
        from ..models import Organization

        org = db.query(Organization).first()
        if not org:
            return brand
        name = (org.name or "").strip()
        if name:
            brand["name"] = name
        brand["support_email"] = org.support_email
        brand["logo_url"] = org.logo_url
        brand["country"] = org.country
        return brand
    except Exception:
        return brand
