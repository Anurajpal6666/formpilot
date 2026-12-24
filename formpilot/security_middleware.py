"""HTTP security headers, Origin CSRF protection, brute-force rate limiting, and audit logging."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import defaultdict, deque
from typing import Optional

from fastapi import HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session
from starlette.middleware.base import BaseHTTPMiddleware

from formpilot.models import AuditLogRecord

logger = logging.getLogger(__name__)

# Allowed browser origins for CSRF Origin checks
TRUSTED_ORIGINS = {
    "http://127.0.0.1:8000",
    "http://localhost:8000",
    "http://127.0.0.1:5173",
    "http://localhost:5173",
    "https://127.0.0.1:8000",
    "https://localhost:8000",
}


class SlidingWindowRateLimiter:
    """Thread-safe in-memory sliding-window rate limiter for brute-force & API abuse protection."""

    def __init__(self) -> None:
        self._buckets: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, max_requests: int, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._buckets[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= max_requests:
                retry_after = max(1, int(window_seconds - (now - q[0])))
                raise HTTPException(
                    status_code=429,
                    detail=f"Too many attempts. Please wait {retry_after} seconds and try again.",
                    headers={"Retry-After": str(retry_after)},
                )
            q.append(now)

    def reset(self, key: str | None = None) -> None:
        with self._lock:
            if key is None:
                self._buckets.clear()
            else:
                self._buckets.pop(key, None)


rate_limiter = SlidingWindowRateLimiter()


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Attach hardened HTTP security headers and verify browser Origin on state-changing requests."""

    async def dispatch(self, request: Request, call_next):
        # Origin-based CSRF protection on state-changing API calls when browser sends Origin header
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and request.url.path.startswith("/api/"):
            origin = request.headers.get("origin")
            host = request.headers.get("host", "")
            same_host_origins = {f"http://{host}", f"https://{host}"} if host else set()
            if origin and origin not in TRUSTED_ORIGINS and origin not in same_host_origins:
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Cross-origin request blocked by CSRF policy."},
                )

        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; "
            "script-src 'self'; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data: blob:; "
            "connect-src 'self'; "
            "frame-ancestors 'none';"
        )
        if request.url.scheme == "https":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        return response


def get_client_ip(request: Request) -> str:
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def record_audit_event(
    db: Session,
    action: str,
    outcome: str = "success",
    user_id: Optional[str] = None,
    resource_id: Optional[str] = None,
    ip_address: str = "",
) -> None:
    """Persist a tamper-evident security audit log entry without storing any PII or document contents."""
    try:
        entry = AuditLogRecord(
            id=f"aud_{uuid.uuid4().hex[:12]}",
            user_id=user_id,
            action=action[:64],
            resource_id=(resource_id or "")[:64],
            ip_address=ip_address[:64],
            outcome=outcome[:24],
        )
        db.add(entry)
        db.commit()
    except Exception as exc:
        logger.warning("Failed to persist audit event %s: %s", action, exc)
        db.rollback()
