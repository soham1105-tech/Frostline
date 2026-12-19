"""Consistent application error envelope, sensitive-field scrubbing & FastAPI handlers."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from frostline.core.logging import get_current_log_context, is_sensitive_key

logger = logging.getLogger("frostline.errors")


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = status.HTTP_400_BAD_REQUEST,
        details: Any | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details


def _scrub_validation_errors(raw_errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove raw user input values from validation errors so passwords/tokens never echo back."""
    sanitized: list[dict[str, Any]] = []
    for err in raw_errors:
        clean = dict(err)
        loc = clean.get("loc") or ()
        loc_parts = [str(p) for p in loc]
        if "input" in clean:
            if any(is_sensitive_key(p) for p in loc_parts) or isinstance(clean["input"], dict):
                clean["input"] = "[REDACTED]"
        sanitized.append(clean)
    return sanitized


def _error_payload(
    code: str,
    message: str,
    details: Any | None = None,
    *,
    request: Request | None = None,
) -> dict[str, Any]:
    ctx = get_current_log_context()
    req_id = getattr(request.state, "request_id", None) if request else None
    trace_id = getattr(request.state, "trace_id", None) if request else None

    error: dict[str, Any] = {"code": code, "message": message}
    resolved_req_id = req_id or ctx.get("request_id")
    resolved_trace_id = trace_id or ctx.get("trace_id")
    if resolved_req_id:
        error["request_id"] = resolved_req_id
    if resolved_trace_id:
        error["trace_id"] = resolved_trace_id
    if details is not None:
        error["details"] = details
    return {"error": error}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(request: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(exc.code, exc.message, exc.details, request=request),
        )

    @app.exception_handler(HTTPException)
    async def handle_http_exception(request: Request, exc: HTTPException) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "HTTP error"
        return JSONResponse(
            status_code=exc.status_code,
            content=_error_payload(f"http_{exc.status_code}", detail, request=request),
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        encoded = jsonable_encoder(exc.errors())
        scrubbed = _scrub_validation_errors(encoded if isinstance(encoded, list) else [])
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content=_error_payload(
                "validation_error",
                "Request validation failed.",
                details=scrubbed,
                request=request,
            ),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.exception(
            "unhandled_exception",
            extra={
                "path": request.url.path,
                "method": request.method,
                "error_type": type(exc).__name__,
            },
        )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content=_error_payload(
                "internal_server_error",
                "An unexpected error occurred. Reference the request_id when reporting.",
                request=request,
            ),
        )
