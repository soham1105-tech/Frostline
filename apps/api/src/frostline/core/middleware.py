"""Security headers, OpenTelemetry W3C traceparent, request correlation & CloudWatch EMF."""

from __future__ import annotations

import logging
import re
import time
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from opentelemetry.trace import SpanKind, StatusCode
from starlette.middleware.base import BaseHTTPMiddleware

from frostline.core.config import get_settings
from frostline.core.logging import bind_log_context, reset_log_context
from frostline.core.metrics import metrics_registry
from frostline.core.telemetry import (
    current_trace_ids,
    emit_cloudwatch_emf,
    extract_trace_context,
    get_tracer,
    inject_trace_headers,
)

logger = logging.getLogger("frostline.http")
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{8,64}$")

_NO_STORE_PREFIXES = (
    "/api/v1/auth",
    "/api/v1/agent",
    "/api/v1/audit",
    "/api/v1/metrics",
    "/api/v1/visual",
)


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
        incoming_corr = request.headers.get("x-correlation-id", "").strip()
        correlation_id = incoming_corr if _SAFE_REQUEST_ID.match(incoming_corr) else request_id

        parent_ctx = extract_trace_context(dict(request.headers))
        tracer = get_tracer("frostline.http")

        start = time.perf_counter()
        with tracer.start_as_current_span(
            "http.request",
            context=parent_ctx,
            kind=SpanKind.SERVER,
            attributes={
                "http.method": request.method,
                "url.path": request.url.path,
                "frostline.request_id": request_id,
                "frostline.correlation_id": correlation_id,
            },
        ) as span:
            trace_id, span_id = current_trace_ids()
            request.state.request_id = request_id
            request.state.correlation_id = correlation_id
            request.state.trace_id = trace_id

            ctx_tokens = bind_log_context(
                request_id=request_id,
                correlation_id=correlation_id,
                trace_id=trace_id,
                span_id=span_id,
            )
            try:
                response = await call_next(request)
                duration_ms = (time.perf_counter() - start) * 1000.0
                span.set_attribute("http.status_code", response.status_code)
                if response.status_code >= 500:
                    span.set_status(StatusCode.ERROR)

                settings = get_settings()
                trace_carrier: dict[str, str] = {}
                inject_trace_headers(trace_carrier)

                # Defense-in-depth HTTP security & correlation headers
                response.headers["X-Request-ID"] = request_id
                response.headers["X-Correlation-ID"] = correlation_id
                if "traceparent" in trace_carrier:
                    response.headers["traceparent"] = trace_carrier["traceparent"]
                response.headers["X-Content-Type-Options"] = "nosniff"
                response.headers["X-Frame-Options"] = "DENY"
                response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
                response.headers["Permissions-Policy"] = (
                    "geolocation=(self), camera=(self), microphone=(self)"
                )
                response.headers["X-XSS-Protection"] = "0"
                if not request.url.path.startswith(("/docs", "/redoc", "/openapi.json")):
                    response.headers["Content-Security-Policy"] = (
                        "default-src 'none'; frame-ancestors 'none'"
                    )
                if settings.frostline_env == "production":
                    response.headers["Strict-Transport-Security"] = (
                        "max-age=31536000; includeSubDomains"
                    )
                if request.url.path.startswith(_NO_STORE_PREFIXES):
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
                        "method": request.method,
                        "path": request.url.path,
                        "route": route_key,
                        "status_code": response.status_code,
                        "duration_ms": round(duration_ms, 2),
                    },
                )
                emit_cloudwatch_emf(
                    dimensions={
                        "Environment": settings.frostline_env,
                        "Route": route_key,
                    },
                    metrics={
                        "RequestCount": (1, "Count"),
                        "LatencyMs": (round(duration_ms, 2), "Milliseconds"),
                        "ServerErrors": (1 if response.status_code >= 500 else 0, "Count"),
                        "ClientErrors": (
                            1 if 400 <= response.status_code < 500 else 0,
                            "Count",
                        ),
                    },
                    properties={
                        "request_id": request_id,
                        "correlation_id": correlation_id,
                        "trace_id": trace_id,
                        "status_code": response.status_code,
                    },
                )
                return response
            except Exception as exc:
                span.record_exception(exc)
                span.set_status(StatusCode.ERROR)
                raise
            finally:
                reset_log_context(ctx_tokens)
