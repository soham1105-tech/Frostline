"""Liveness (/health) and dependency readiness (/ready) routes."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.auth.dependencies import require_roles
from frostline.core.config import get_settings
from frostline.core.metrics import metrics_registry
from frostline.db.models import District, Region, User, UserRole
from frostline.db.session import get_db_session, get_pool_stats

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


@router.get("/health")
async def health(session: AsyncSession = Depends(get_db_session)) -> dict[str, Any]:
    settings = get_settings()
    district_payload = {
        "code": settings.default_district_code,
        "name": "Lahaul-Spiti",
        "region": "Himachal Pradesh",
        "provenance": "verified",
    }
    try:
        stmt = (
            select(District, Region)
            .join(Region, District.region_code == Region.code)
            .where(District.code == settings.default_district_code)
        )
        row = (await session.execute(stmt)).first()
        if row is not None:
            district, region = row
            district_payload = {
                "code": district.code,
                "name": district.name,
                "headquarters": district.headquarters,
                "region_code": region.code,
                "region": region.name,
                "provenance": district.provenance,
            }
    except Exception:  # noqa: BLE001
        logger.warning("Database lookup unavailable during /health check; using config metadata.")

    return {
        "status": "ok",
        "service": "frostline-api",
        "environment": settings.frostline_env,
        "operational_district": district_payload,
    }


@router.get("/ready")
async def ready(session: AsyncSession = Depends(get_db_session)) -> JSONResponse:
    checks: dict[str, Any] = {
        "database": {"status": "error"},
        "postgis": {"status": "error"},
    }
    try:
        await session.execute(text("SELECT 1"))
        checks["database"] = {"status": "ok"}
        postgis_version = (await session.execute(text("SELECT PostGIS_Version()"))).scalar_one()
        checks["postgis"] = {"status": "ok", "version": str(postgis_version)}
    except Exception:  # noqa: BLE001
        logger.exception("Database or PostGIS readiness check failed.")
        checks["error"] = "Database or PostGIS readiness check failed."
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "checks": checks},
        )

    return JSONResponse(
        status_code=status.HTTP_200_OK,
        content={"status": "ready", "checks": checks},
    )


@router.get("/metrics")
async def operational_metrics(
    _: User = Depends(require_roles(UserRole.COMMANDER, UserRole.ADMIN)),
) -> dict[str, Any]:
    """Structured operational metrics for commanders and administrators."""
    return metrics_registry.snapshot(db_pool=get_pool_stats())
