"""Weather intelligence API endpoints (on-demand sync, latest freshness, history)."""

from __future__ import annotations

import hmac
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.auth.dependencies import assert_district_scope, require_roles
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.security import decode_access_token
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session
from frostline.geospatial.models import Settlement
from frostline.weather.models import WeatherSnapshot
from frostline.weather.schemas import (
    DistrictWeatherLatestResponse,
    ScheduledWeatherSyncResponse,
    SettlementLatestWeatherResponse,
    WeatherHistoryResponse,
    WeatherSyncRequest,
    WeatherSyncResponse,
)
from frostline.weather.service import (
    classify_freshness,
    get_latest_snapshot_map,
    sync_all_active_districts_weather,
    sync_district_weather,
    to_snapshot_response,
)

router = APIRouter(prefix="/weather", tags=["weather"])


@router.post("/sync", response_model=WeatherSyncResponse)
async def trigger_weather_sync(
    body: WeatherSyncRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> WeatherSyncResponse:
    district = await session.get(District, body.district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{body.district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, district.code)

    return await sync_district_weather(
        session,
        district_code=district.code,
        settlement_codes=body.settlement_codes,
        actor=actor,
        use_advisory_lock=True,
    )


@router.post("/scheduled-sync", response_model=ScheduledWeatherSyncResponse)
async def trigger_scheduled_weather_sync(
    authorization: str | None = Header(default=None, alias="Authorization"),
    scheduler_token: str | None = Header(default=None, alias="X-Frostline-Scheduler-Token"),
    session: AsyncSession = Depends(get_db_session),
) -> ScheduledWeatherSyncResponse:
    """EventBridge Scheduler / Admin single-leader weather sync across all active districts."""
    settings = get_settings()
    actor: User | None = None
    trigger_source = "eventbridge_scheduler"

    if scheduler_token is not None:
        expected = settings.scheduler_shared_token
        if not expected or not hmac.compare_digest(scheduler_token.strip(), expected):
            raise AppError(
                code="invalid_scheduler_token",
                message="Invalid or unconfigured scheduler authentication token.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
    elif authorization and authorization.lower().startswith("bearer "):
        import uuid

        raw_token = authorization.split(" ", 1)[1].strip()
        payload = decode_access_token(raw_token)
        sub = payload.get("sub")
        user_id = uuid.UUID(str(sub)) if sub else None
        actor = await session.get(User, user_id) if user_id else None
        if actor is None or not actor.is_active:
            raise AppError(
                code="invalid_token",
                message="Authentication required.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        if actor.role_enum != UserRole.ADMIN:
            raise AppError(
                code="insufficient_permissions",
                message="Scheduled multi-district weather sync requires admin or scheduler auth.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        trigger_source = "admin_manual_scheduled_sync"
    else:
        raise AppError(
            code="authentication_required",
            message="Provide X-Frostline-Scheduler-Token or Admin Bearer credentials.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    return await sync_all_active_districts_weather(
        session,
        actor=actor,
        trigger_source=trigger_source,
    )


@router.get(
    "/districts/{district_code}/latest",
    response_model=DistrictWeatherLatestResponse,
)
async def get_district_latest_weather(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> DistrictWeatherLatestResponse:
    district = await session.get(District, district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    settings = get_settings()
    now = datetime.now(UTC)
    settlements = (
        await session.execute(
            select(Settlement)
            .where(Settlement.district_code == district_code)
            .order_by(Settlement.code.asc())
        )
    ).scalars().all()
    latest_map = await get_latest_snapshot_map(session, district_code)

    items: list[SettlementLatestWeatherResponse] = []
    for s in settlements:
        snap = latest_map.get(s.code)
        freshness, age_min = classify_freshness(
            snap.fetched_at if snap else None,
            now=now,
            fresh_minutes=settings.weather_fresh_minutes,
            stale_minutes=settings.weather_stale_minutes,
        )
        items.append(
            SettlementLatestWeatherResponse(
                settlement_code=s.code,
                settlement_name=s.name,
                valley=s.valley,
                elevation_m=s.elevation_m,
                freshness_status=freshness,
                age_minutes=age_min,
                latest_snapshot=to_snapshot_response(snap) if snap else None,
            )
        )

    return DistrictWeatherLatestResponse(
        district_code=district_code,
        checked_at=now,
        fresh_threshold_minutes=settings.weather_fresh_minutes,
        stale_threshold_minutes=settings.weather_stale_minutes,
        items=items,
    )


@router.get(
    "/settlements/{settlement_code}/history",
    response_model=WeatherHistoryResponse,
)
async def get_settlement_weather_history(
    settlement_code: str,
    limit: int = Query(default=24, ge=1, le=200),
    session: AsyncSession = Depends(get_db_session),
) -> WeatherHistoryResponse:
    settlement = await session.get(Settlement, settlement_code)
    if settlement is None:
        raise AppError(
            code="settlement_not_found",
            message=f"Settlement '{settlement_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    total = (
        await session.execute(
            select(func.count(WeatherSnapshot.id)).where(
                WeatherSnapshot.settlement_code == settlement_code
            )
        )
    ).scalar_one()
    rows = (
        await session.execute(
            select(WeatherSnapshot)
            .where(WeatherSnapshot.settlement_code == settlement_code)
            .order_by(desc(WeatherSnapshot.fetched_at))
            .limit(limit)
        )
    ).scalars().all()

    return WeatherHistoryResponse(
        settlement_code=settlement_code,
        items=[to_snapshot_response(r) for r in rows],
        total=total,
    )
