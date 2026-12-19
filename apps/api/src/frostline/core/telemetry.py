"""OpenTelemetry distributed tracing (W3C traceparent), SQLAlchemy spans & CloudWatch EMF."""

from __future__ import annotations

import json
import logging
import time
from typing import Any

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import SpanProcessor, TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor, SpanExporter
from opentelemetry.trace.propagation.tracecontext import TraceContextTextMapPropagator
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

from frostline.core.config import get_settings

logger = logging.getLogger("frostline.telemetry")
_emf_logger = logging.getLogger("frostline.emf")

_propagator = TraceContextTextMapPropagator()
_provider: TracerProvider | None = None
_instrumented_engines: set[int] = set()


def init_telemetry() -> TracerProvider:
    """Initialize process-wide OpenTelemetry TracerProvider safely (idempotent)."""
    global _provider
    if _provider is not None:
        return _provider

    settings = get_settings()
    resource = Resource.create(
        {
            "service.name": settings.otel_service_name,
            "service.version": "1.0.0",
            "deployment.environment": settings.frostline_env,
        }
    )
    provider = TracerProvider(resource=resource)
    trace.set_tracer_provider(provider)
    _provider = provider
    return provider


def get_tracer(name: str = "frostline") -> trace.Tracer:
    init_telemetry()
    return trace.get_tracer(name)


def extract_trace_context(headers: dict[str, str]) -> Any:
    return _propagator.extract(carrier={k.lower(): v for k, v in headers.items()})


def inject_trace_headers(carrier: dict[str, str]) -> dict[str, str]:
    _propagator.inject(carrier=carrier)
    return carrier


def current_trace_ids() -> tuple[str | None, str | None]:
    span = trace.get_current_span()
    ctx = span.get_span_context() if span else None
    if ctx and ctx.is_valid:
        return f"{ctx.trace_id:032x}", f"{ctx.span_id:016x}"
    return None, None


def attach_in_memory_span_exporter_for_tests(exporter: SpanExporter) -> SpanProcessor:
    provider = init_telemetry()
    processor = SimpleSpanProcessor(exporter)
    provider.add_span_processor(processor)
    return processor


def detach_span_processor_for_tests(processor: SpanProcessor) -> None:
    provider = init_telemetry()
    active = getattr(provider, "_active_span_processor", None)
    processors = getattr(active, "_span_processors", None)
    if isinstance(processors, tuple) and processor in processors:
        active._span_processors = tuple(p for p in processors if p is not processor)


def _sql_operation_name(statement: str) -> str:
    stripped = statement.strip().upper()
    for verb in ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "CREATE", "ALTER"):
        if stripped.startswith(verb):
            return verb
    return "SQL"


def instrument_sqlalchemy_engine(engine: AsyncEngine) -> None:
    """Attach lightweight OpenTelemetry spans to SQLAlchemy cursor execution (no PII params)."""
    sync_engine = engine.sync_engine
    eng_id = id(sync_engine)
    if eng_id in _instrumented_engines:
        return
    _instrumented_engines.add(eng_id)

    @event.listens_for(sync_engine, "before_cursor_execute")
    def _before_cursor_execute(conn, _cursor, statement, _parameters, _context, _executemany):
        op = _sql_operation_name(statement)
        span = get_tracer("frostline.db").start_span(
            f"db.{op.lower()}",
            attributes={"db.system": "postgresql", "db.operation": op},
        )
        conn.info.setdefault("_otel_spans", []).append(span)

    @event.listens_for(sync_engine, "after_cursor_execute")
    def _after_cursor_execute(conn, _cursor, _statement, _parameters, _context, _executemany):
        stack = conn.info.get("_otel_spans")
        if stack:
            span = stack.pop()
            span.end()

    @event.listens_for(sync_engine, "handle_error")
    def _handle_error(exc_context):
        conn = exc_context.connection
        stack = conn.info.get("_otel_spans") if conn is not None else None
        if stack:
            span = stack.pop()
            if exc_context.original_exception:
                span.record_exception(exc_context.original_exception)
            span.end()


def build_cloudwatch_emf_payload(
    *,
    namespace: str,
    dimensions: dict[str, str],
    metrics: dict[str, tuple[float | int, str]],
    properties: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a spec-compliant AWS CloudWatch Embedded Metric Format (EMF) JSON document."""
    metric_defs = [{"Name": name, "Unit": unit} for name, (_val, unit) in metrics.items()]
    payload: dict[str, Any] = {
        "_aws": {
            "Timestamp": int(time.time() * 1000),
            "CloudWatchMetrics": [
                {
                    "Namespace": namespace,
                    "Dimensions": [list(dimensions.keys())] if dimensions else [[]],
                    "Metrics": metric_defs,
                }
            ],
        }
    }
    payload.update(dimensions)
    for name, (val, _unit) in metrics.items():
        payload[name] = val
    if properties:
        payload.update(properties)
    return payload


def emit_cloudwatch_emf(
    *,
    dimensions: dict[str, str],
    metrics: dict[str, tuple[float | int, str]],
    properties: dict[str, Any] | None = None,
) -> None:
    """Emit CloudWatch EMF JSON line to stdout when FROSTLINE_CLOUDWATCH_EMF_ENABLED=true."""
    settings = get_settings()
    if not settings.cloudwatch_emf_enabled:
        return
    emf = build_cloudwatch_emf_payload(
        namespace=settings.cloudwatch_namespace,
        dimensions=dimensions,
        metrics=metrics,
        properties=properties,
    )
    _emf_logger.info(json.dumps(emf, default=str))
