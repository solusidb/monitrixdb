"""Policy for forcing the bootstrap admin to replace the initial password."""
from __future__ import annotations

import hmac
import os

SHIPPED_DEFAULT_PASSWORD = "ChangeMe-MonitrixDB-Now!"
PASSWORD_CHANGE_ALLOWED_PATHS = frozenset({"/auth/me", "/auth/password"})


def force_password_change_enabled() -> bool:
    return (os.getenv("FORCE_PASSWORD_CHANGE") or "true").strip().lower() not in ("0", "false", "no", "off")


def is_bootstrap_password(password: str, default_password: str) -> bool:
    candidate = (password or "").encode()
    return any(
        hmac.compare_digest(candidate, known.encode())
        for known in {default_password, SHIPPED_DEFAULT_PASSWORD}
        if known
    )


def must_change_password(username: str, password: str, default_username: str, default_password: str) -> bool:
    if not force_password_change_enabled():
        return False
    if (username or "").lower() != (default_username or "").lower():
        return False
    return is_bootstrap_password(password, default_password)
