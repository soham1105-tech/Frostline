"""FastAPI application factory for FROSTLINE."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from frostline.agent.router import router as agent_router
from frostline.audit.router import router as audit_router
from frostline.auth.router import router as auth_router
from frostline.community.router import router as community_router
from frostline.core.config import get_settings
from frostline.core.errors import register_exception_handlers
from frostline.core.logging import configure_logging
from frostline.core.metrics import metrics_registry
from frostline.core.middleware import SecurityAndTelemetryMiddleware
from frostline.core.telemetry import init_telemetry
from frostline.digital_twin.router import router as digital_twin_router
from frostline.events.router import router as events_router
from frostline.geospatial.router import router as geospatial_router
from frostline.health.router import router as health_router
from frostline.intelligence.router import router as intelligence_router
from frostline.isolation.router import router as isolation_router
from frostline.operations.router import router as operations_router
from frostline.resources.router import router as resources_router
from frostline.vision.router import router as vision_router
from frostline.weather.router import router as weather_router
from frostline.weather.service import weather_scheduler_loop


@asynccontextmanager
async def _lifespan(_: FastAPI):
    settings = get_settings()
    stop_event = asyncio.Event()
    scheduler_task: asyncio.Task[None] | None = None

    if (
        settings.weather_scheduler_enabled
        and settings.scheduler_mode == "inprocess"
        and settings.frostline_env != "test"
    ):
        metrics_registry.scheduler.enabled = True
        scheduler_task = asyncio.create_task(weather_scheduler_loop(stop_event))
    else:
        metrics_registry.scheduler.enabled = False
    try:
        yield
    finally:
        if scheduler_task is not None:
            stop_event.set()
            scheduler_task.cancel()
            try:
                await scheduler_task
            except asyncio.CancelledError:
                pass


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    init_telemetry()

    is_prod = settings.frostline_env == "production"
    app = FastAPI(
        title="FROSTLINE API",
        description="Predict. Prepare. Protect. Himalayan winter disaster intelligence API.",
        version="1.0.0",
        lifespan=_lifespan,
        docs_url=None if is_prod else "/docs",
        redoc_url=None if is_prod else "/redoc",
    )

    app.add_middleware(SecurityAndTelemetryMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "Idempotency-Key",
            "Last-Event-ID",
            "X-Request-ID",
            "X-Correlation-ID",
            "traceparent",
            "tracestate",
        ],
        expose_headers=["X-Request-ID", "X-Correlation-ID", "traceparent"],
    )

    register_exception_handlers(app)

    api_prefix = "/api/v1"
    app.include_router(health_router, prefix=api_prefix)
    app.include_router(auth_router, prefix=api_prefix)
    app.include_router(audit_router, prefix=api_prefix)
    app.include_router(geospatial_router, prefix=api_prefix)
    app.include_router(intelligence_router, prefix=api_prefix)
    app.include_router(weather_router, prefix=api_prefix)
    app.include_router(isolation_router, prefix=api_prefix)
    app.include_router(resources_router, prefix=api_prefix)
    app.include_router(digital_twin_router, prefix=api_prefix)
    app.include_router(operations_router, prefix=api_prefix)
    app.include_router(agent_router, prefix=api_prefix)
    app.include_router(community_router, prefix=api_prefix)
    app.include_router(vision_router, prefix=api_prefix)
    app.include_router(events_router, prefix=api_prefix)

    return app


app = create_app()
