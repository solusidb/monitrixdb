"""Simple in-memory IP rate limiter (no external deps)."""
from __future__ import annotations

import os
import time
from collections import defaultdict, deque
from threading import Lock
from typing import Deque, Dict

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

# path prefix → (max requests, window seconds)
DEFAULT_LIMITS = {
    "/auth/login": (10, 60),
    "/auth/google/login": (20, 60),
}


class LoginRateLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, limits: Dict[str, tuple] | None = None):
        super().__init__(app)
        self.enabled = os.getenv("ENABLE_LOGIN_RATE_LIMIT", "true").lower() in (
            "1",
            "true",
            "yes",
            "on",
        )
        self.limits = limits or DEFAULT_LIMITS
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = Lock()

    def _client_ip(self, request: Request) -> str:
        forwarded = request.headers.get("x-forwarded-for") or ""
        if forwarded:
            return forwarded.split(",")[0].strip() or "unknown"
        if request.client and request.client.host:
            return request.client.host
        return "unknown"

    async def dispatch(self, request: Request, call_next) -> Response:
        if not self.enabled or request.method.upper() != "POST":
            return await call_next(request)

        path = request.url.path.rstrip("/") or "/"
        matched = None
        for prefix, cfg in self.limits.items():
            p = prefix.rstrip("/")
            if path == p or path.startswith(p + "/"):
                matched = cfg
                break
        if not matched:
            return await call_next(request)

        max_req, window = matched
        key = f"{self._client_ip(request)}:{path}"
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= max_req:
                return JSONResponse(
                    status_code=429,
                    content={
                        "detail": f"Too many login attempts. Try again in {window}s.",
                    },
                    headers={"Retry-After": str(window)},
                )
            q.append(now)

        return await call_next(request)
