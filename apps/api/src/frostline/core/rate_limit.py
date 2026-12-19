"""Sliding-window rate limiter with trusted-proxy IP extraction and bounded memory."""

from __future__ import annotations

import time
from collections import defaultdict, deque
from threading import Lock

from fastapi import Request, status

from frostline.core.config import get_settings
from frostline.core.errors import AppError

_MAX_TRACKED_KEYS = 5000


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._lock = Lock()
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def _evict_expired_locked(self, now: float, window_seconds: int) -> None:
        if len(self._events) <= _MAX_TRACKED_KEYS:
            return
        stale_keys = [
            k
            for k, bucket in self._events.items()
            if not bucket or (now - bucket[-1]) >= window_seconds
        ]
        for k in stale_keys:
            self._events.pop(k, None)

    def check(self, *, key: str, limit: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        with self._lock:
            self._evict_expired_locked(now, window_seconds)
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
    """Resolve client IP safely without trusting client-spoofable leftmost X-Forwarded-For hops.

    When FROSTLINE_TRUSTED_PROXY_HOPS == 0 (default), always uses peer socket IP.
    When > 0 (behind CloudFront/ALB/App Runner), extracts the rightmost Nth proxy-appended IP.
    """
    settings = get_settings()
    trusted_hops = max(0, settings.trusted_proxy_hops)
    if trusted_hops > 0:
        forwarded = request.headers.get("x-forwarded-for")
        if forwarded:
            hops = [h.strip() for h in forwarded.split(",") if h.strip()]
            if hops:
                idx = max(0, len(hops) - trusted_hops)
                return hops[idx]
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
