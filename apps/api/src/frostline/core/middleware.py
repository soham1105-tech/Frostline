"""Security headers, request-ID correlation, and structured access telemetry middleware."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from frostline.core.config import get_settings
from frostline.core.metrics import metrics_registry

logger = logging.getLogger("frostline.http")
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")


def _normalize_route_key(request: Request) -> str:
    route = request.scope.get("route")
    path_template = getattr(route, "path", None) or request.url.path
    return f"{request.method} {path_template}"


class SecurityAndTelemetryMiddleware(BaseHTTPMiddleware):
    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming_id = request.headers.get("x-request-id", "").strip()
        request_id = incoming_id if _SAFE_REQUEST_ID.match(incoming_id) else str(uuid.uuid4())
        request.state.request_id = request_id

        start = time.perf_counter()
        response = await call_next(request)
        duration_ms = (time.perf_counter() - start) * 1000.0

        settings = get_settings()

        # Defense-in-depth HTTP security headers
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["Permissions-Policy"] = "geolocation=(self), camera=(), microphone=()"
        response.headers["X-XSS-Protection"] = "0"
        if settings.frostline_env == "production":
            response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
        if request.url.path.startswith(("/api/v1/auth", "/api/v1/agent", "/api/v1/audit")):
            response.headers["Cache-Control"] = "no-store"

        route_key = _normalize_route_key(request)
        metrics_registry.record_http(
            route_key=route_key,
            status_code=response.status_code,
            duration_ms=duration_ms,
        )

        logger.info(
            "http_request",
            extra={
                "request_id": request_id,
                "method": request.method,
                "path": request.url.path,
                "status_code": response.status_code,
                "duration_ms": round(duration_ms, 2),
            },
        )
        return response
