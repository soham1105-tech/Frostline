"""Sliding-window rate limiter protecting auth and public submission endpoints."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Request, status

from frostline.core.config import get_settings
from frostline.core.errors import AppError


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._lock = Lock()
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def check(self, *, key: str, limit: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        with self._lock:
            bucket = self._events[key]
            while bucket and (now - bucket[0]) >= window_seconds:
                bucket.popleft()
            if len(bucket) >= limit:
                raise AppError(
                    code="rate_limit_exceeded",
                    message=(
                        f"Too many requests. Limit is {limit} requests per "
                        f"{window_seconds} seconds. Please wait before retrying."
                    ),
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                )
            bucket.append(now)

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


rate_limiter = SlidingWindowLimiter()


def client_fingerprint(request: Request) -> str:
    """Resolve client IP safely (first hop of X-Forwarded-For or peer address)."""
    forwarded = request.headers.get("x-forwarded-for")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def enforce_rate_limit(
    request: Request,
    *,
    scope: str,
    limit: int,
    window_seconds: int = 60,
    subject: str | None = None,
) -> None:
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return
    identity = subject or client_fingerprint(request)
    rate_limiter.check(key=f"{scope}:{identity}", limit=limit, window_seconds=window_seconds)
