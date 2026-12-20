"""Liveness (/health), deep dependency readiness (/ready) & enriched operational /metrics."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.auth.dependencies import require_roles
from frostline.core.config import get_settings
from frostline.core.metrics import metrics_registry
from frostline.db.models import District, Region, User, UserRole
from frostline.db.session import get_db_session, get_pool_stats
from frostline.events.models import DomainOutboxEvent, OutboxStatus
from frostline.geospatial.models import Settlement
from frostline.weather.schemas import FreshnessStatus
from frostline.weather.service import classify_freshness, get_latest_snapshot_map

logger = logging.getLogger(__name__)
router = APIRouter(tags=["health"])


async def _collect_outbox_counts(session: AsyncSession) -> dict[str, int]:
    counts = {s.value: 0 for s in OutboxStatus}
    rows = (
        await session.execute(
            select(DomainOutboxEvent.status, func.count(DomainOutboxEvent.sequence_no)).group_by(
                DomainOutboxEvent.status
            )
        )
    ).all()
    for st, cnt in rows:
        counts[str(st)] = int(cnt)
    return counts


async def _collect_weather_freshness(session: AsyncSession) -> dict[str, Any]:
    settings = get_settings()
    now = datetime.now(UTC)
    buckets = {f.value: 0 for f in FreshnessStatus}
    active_codes = list(
        (await session.execute(select(District.code).where(District.is_active.is_(True))))
        .scalars()
        .all()
    )
    for d_code in active_codes:
        settlement_codes = list(
            (
                await session.execute(
                    select(Settlement.code).where(Settlement.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        latest = await get_latest_snapshot_map(session, d_code)
        for s_code in settlement_codes:
            snap = latest.get(s_code)
            freshness, _ = classify_freshness(
                snap.fetched_at if snap else None,
                now=now,
                fresh_minutes=settings.weather_fresh_minutes,
                stale_minutes=settings.weather_stale_minutes,
            )
            buckets[freshness.value] += 1
    return {
        "active_districts": len(active_codes),
        "counts": buckets,
    }


def _check_media_storage_health() -> dict[str, Any]:
    settings = get_settings()
    if settings.media_storage_backend == "s3":
        if not settings.media_s3_bucket:
            return {"status": "error", "backend": "s3", "reason": "missing_bucket"}
        return {
            "status": "ok",
            "backend": "s3",
            "bucket": settings.media_s3_bucket,
            "kms_configured": bool(settings.media_s3_kms_key_id),
            "endpoint_mode": "localstack" if settings.aws_endpoint_url else "aws",
        }
    try:
        root = Path(settings.media_storage_dir).resolve()
        root.mkdir(parents=True, exist_ok=True)
        return {"status": "ok", "backend": "local"}
    except OSError:
        return {"status": "error", "backend": "local", "reason": "unwritable_media_dir"}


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
    media_check = _check_media_storage_health()
    checks: dict[str, Any] = {
        "database": {"status": "error"},
        "postgis": {"status": "error"},
        "media_storage": media_check,
    }
    try:
        await session.execute(text("SELECT 1"))
        checks["database"] = {"status": "ok"}
        postgis_version = (await session.execute(text("SELECT PostGIS_Version()"))).scalar_one()
        checks["postgis"] = {"status": "ok", "version": str(postgis_version)}

        outbox_counts = await _collect_outbox_counts(session)
        checks["outbox"] = {
            "status": "degraded" if outbox_counts.get("dead_letter", 0) > 0 else "ok",
            "counts": outbox_counts,
        }
        wx_fresh = await _collect_weather_freshness(session)
        checks["weather_freshness"] = {
            "status": (
                "degraded"
                if wx_fresh["counts"]["expired"] > 0 and wx_fresh["counts"]["fresh"] == 0
                else "ok"
            ),
            **wx_fresh,
        }
    except Exception:  # noqa: BLE001
        logger.exception("Database or PostGIS readiness check failed.")
        checks["error"] = "Database or PostGIS readiness check failed."
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "not_ready", "checks": checks},
        )

    if media_check["status"] != "ok":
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
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Structured operational metrics for commanders, administrators & SRE dashboards."""
    settings = get_settings()
    snap = metrics_registry.snapshot(db_pool=get_pool_stats())
    snap["outbox"] = await _collect_outbox_counts(session)
    snap["weather_freshness"] = await _collect_weather_freshness(session)
    snap["telemetry"] = {
        "otel_service_name": settings.otel_service_name,
        "otlp_exporter_configured": bool(settings.otel_exporter_otlp_endpoint),
        "cloudwatch_emf_enabled": settings.cloudwatch_emf_enabled,
        "cloudwatch_namespace": settings.cloudwatch_namespace,
        "scheduler_mode": settings.scheduler_mode,
        "media_storage_backend": settings.media_storage_backend,
    }
    return snap
