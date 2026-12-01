"""In-process rate limiting.

Documented limitation: limits are per backend process. A multi-instance deployment would need a
shared store (e.g. Redis). The free deployment profile runs a single instance.
"""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Depends, Request

from app.config import get_settings
from app.core.errors import RateLimitError
from app.core.security import decode_access_token
from app.db.models import User
from app.db.session import get_db
from app.logging_config import logger
from sqlalchemy.orm import Session


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._events: dict[str, deque[float]] = defaultdict(deque)
        self._lock = Lock()
        self._last_prune = 0.0

    def hit(self, key: str, limit: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            bucket = self._events[key]
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket[0])))
                raise RateLimitError(
                    f"Too many requests. Try again in about {retry_after} seconds.",
                    code="rate_limited",
                )
            bucket.append(now)
            if now - self._last_prune > 300:
                self._prune(cutoff)
                self._last_prune = now

    def _prune(self, cutoff: float) -> None:
        empty: list[str] = []
        for key, bucket in self._events.items():
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if not bucket:
                empty.append(key)
        for key in empty:
            del self._events[key]

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


limiter = SlidingWindowLimiter()


def client_ip(request: Request) -> str:
    # Render/most proxies forward the real client via X-Forwarded-For.
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def ip_rate_limit(setting_name: str):
    def dependency(request: Request) -> None:
        limit = getattr(get_settings(), setting_name)
        limiter.hit(f"ip:{client_ip(request)}:{setting_name}", limit)

    return dependency


def user_rate_limit(setting_name: str):
    def dependency(
        request: Request,
        db: Session = Depends(get_db),
    ) -> User:
        # Resolve the token here so the key is per user, not per IP.
        from app.core.deps import get_current_user_from_request

        user = get_current_user_from_request(request, db)
        limit = getattr(get_settings(), setting_name)
        limiter.hit(f"user:{user.id}:{setting_name}", limit)
        return user

    return dependency


def log_rate_limit_violation(key: str) -> None:  # pragma: no cover - hook for future metrics
    logger.warning("rate limit exceeded for %s", key)


def _extract_email_unused(token: str) -> str | None:  # pragma: no cover
    try:
        return decode_access_token(token).get("email")
    except Exception:
        return None
