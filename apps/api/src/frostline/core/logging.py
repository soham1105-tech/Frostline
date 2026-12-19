"""Structured JSON logging with ContextVar correlation/trace IDs and secret redaction."""

from __future__ import annotations

import json
import logging
from contextvars import ContextVar, Token
from datetime import UTC, datetime
from typing import Any

_REQUEST_ID_CTX: ContextVar[str | None] = ContextVar("frostline_request_id", default=None)
_CORRELATION_ID_CTX: ContextVar[str | None] = ContextVar("frostline_correlation_id", default=None)
_TRACE_ID_CTX: ContextVar[str | None] = ContextVar("frostline_trace_id", default=None)
_SPAN_ID_CTX: ContextVar[str | None] = ContextVar("frostline_span_id", default=None)

_STANDARD_RECORD_ATTRS = frozenset(
    {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "message",
        "asctime",
        "taskName",
    }
)

_SENSITIVE_KEY_TOKENS = (
    "password",
    "passwd",
    "secret",
    "token",
    "authorization",
    "api_key",
    "apikey",
    "credential",
    "cookie",
)


def is_sensitive_key(key: str) -> bool:
    lowered = key.lower().replace("-", "_")
    return any(tok in lowered for tok in _SENSITIVE_KEY_TOKENS)


def redact_sensitive(value: Any, *, key_hint: str | None = None) -> Any:
    if key_hint and is_sensitive_key(key_hint):
        return "[REDACTED]"
    if isinstance(value, dict):
        return {str(k): redact_sensitive(v, key_hint=str(k)) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_sensitive(item) for item in value]
    return value


def bind_log_context(
    *,
    request_id: str | None = None,
    correlation_id: str | None = None,
    trace_id: str | None = None,
    span_id: str | None = None,
) -> dict[str, Token[str | None]]:
    tokens: dict[str, Token[str | None]] = {}
    if request_id is not None:
        tokens["request_id"] = _REQUEST_ID_CTX.set(request_id)
    if correlation_id is not None:
        tokens["correlation_id"] = _CORRELATION_ID_CTX.set(correlation_id)
    if trace_id is not None:
        tokens["trace_id"] = _TRACE_ID_CTX.set(trace_id)
    if span_id is not None:
        tokens["span_id"] = _SPAN_ID_CTX.set(span_id)
    return tokens


def reset_log_context(tokens: dict[str, Token[str | None]]) -> None:
    mapping = {
        "request_id": _REQUEST_ID_CTX,
        "correlation_id": _CORRELATION_ID_CTX,
        "trace_id": _TRACE_ID_CTX,
        "span_id": _SPAN_ID_CTX,
    }
    for key, tok in tokens.items():
        var = mapping.get(key)
        if var is not None:
            var.reset(tok)


def get_current_log_context() -> dict[str, str | None]:
    return {
        "request_id": _REQUEST_ID_CTX.get(),
        "correlation_id": _CORRELATION_ID_CTX.get(),
        "trace_id": _TRACE_ID_CTX.get(),
        "span_id": _SPAN_ID_CTX.get(),
    }


class JsonLogFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }

        # Attach bound request/correlation/trace context automatically
        for ctx_key, ctx_val in get_current_log_context().items():
            if ctx_val is not None:
                payload[ctx_key] = ctx_val

        # Serialize all extra fields safely with automatic secret redaction
        for attr, val in record.__dict__.items():
            if attr in _STANDARD_RECORD_ATTRS or attr.startswith("_"):
                continue
            payload[attr] = redact_sensitive(val, key_hint=attr)

        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    root = logging.getLogger()
    root.setLevel(level.upper())
    handler = logging.StreamHandler()
    handler.setFormatter(JsonLogFormatter())
    root.handlers.clear()
    root.addHandler(handler)
