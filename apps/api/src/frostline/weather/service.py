"""Weather ingestion, freshness classification, history queries, and scheduler."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.core.config import get_settings
from frostline.core.metrics import metrics_registry
from frostline.core.provenance import DataProvenance
from frostline.db.models import User
from frostline.db.session import get_session_factory
from frostline.geospatial.models import Settlement
from frostline.weather import open_meteo
from frostline.weather.models import WeatherSnapshot
from frostline.weather.schemas import (
    FreshnessStatus,
    WeatherSnapshotResponse,
    WeatherSyncErrorItem,
    WeatherSyncResponse,
)

logger = logging.getLogger(__name__)


def classify_freshness(
    fetched_at: datetime | None,
    *,
    now: datetime | None = None,
    fresh_minutes: int = 60,
    stale_minutes: int = 360,
) -> tuple[FreshnessStatus, float | None]:
    if fetched_at is None:
        return FreshnessStatus.UNAVAILABLE, None
    reference = now or datetime.now(UTC)
    age_min = max(0.0, (reference - fetched_at.astimezone(UTC)).total_seconds() / 60.0)
    if age_min <= fresh_minutes:
        return FreshnessStatus.FRESH, round(age_min, 1)
    if age_min <= stale_minutes:
        return FreshnessStatus.STALE, round(age_min, 1)
    return FreshnessStatus.EXPIRED, round(age_min, 1)


def to_snapshot_response(snap: WeatherSnapshot) -> WeatherSnapshotResponse:
    return WeatherSnapshotResponse(
        id=snap.id,
        district_code=snap.district_code,
        settlement_code=snap.settlement_code,
        provider=snap.provider,
        provenance=DataProvenance(snap.provenance),
        observation_type=snap.observation_type,
        is_forecast=snap.observation_type == "model_forecast",
        forecast_horizon_hours=snap.forecast_horizon_hours,
        dem_elevation_m=snap.dem_elevation_m,
        temperature_c=snap.temperature_c,
        apparent_temperature_c=snap.apparent_temperature_c,
        snowfall_cm=snap.snowfall_cm,
        snow_depth_m=snap.snow_depth_m,
        precipitation_mm=snap.precipitation_mm,
        wind_speed_kmh=snap.wind_speed_kmh,
        wind_gusts_kmh=snap.wind_gusts_kmh,
        freezing_level_m=snap.freezing_level_m,
        next_24h_snowfall_cm=snap.next_24h_snowfall_cm,
        next_24h_min_temp_c=snap.next_24h_min_temp_c,
        next_72h_snowfall_cm=snap.next_72h_snowfall_cm,
        valid_at=snap.valid_at,
        fetched_at=snap.fetched_at,
        expires_at=snap.expires_at,
    )


async def sync_district_weather(
    session: AsyncSession,
    *,
    district_code: str,
    settlement_codes: list[str] | None = None,
    actor: User | None = None,
) -> WeatherSyncResponse:
    """Fetch Open-Meteo forecasts for district settlements and append immutable snapshots."""
    settings = get_settings()
    stmt = select(Settlement).where(Settlement.district_code == district_code)
    if settlement_codes:
        stmt = stmt.where(Settlement.code.in_(settlement_codes))
    settlements = (await session.execute(stmt.order_by(Settlement.code.asc()))).scalars().all()

    sem = asyncio.Semaphore(4)
    synced: list[str] = []
    errors: list[WeatherSyncErrorItem] = []

    async def _fetch_one(s: Settlement):
        async with sem:
            try:
                raw = await open_meteo.fetch_open_meteo_forecast(
                    s.latitude, s.longitude, elevation_m=s.elevation_m
                )
                parsed = open_meteo.parse_open_meteo_payload(raw)
                return s, parsed, None
            except Exception as exc:  # noqa: BLE001
                return s, None, str(exc)

    results = await asyncio.gather(*[_fetch_one(s) for s in settlements])
    now = datetime.now(UTC)
    expires_at = now + timedelta(minutes=settings.weather_fresh_minutes)

    for settlement, parsed, error_msg in results:
        if error_msg or parsed is None:
            errors.append(
                WeatherSyncErrorItem(
                    settlement_code=settlement.code,
                    error=error_msg or "Unknown weather fetch failure",
                )
            )
            continue

        snapshot = WeatherSnapshot(
            district_code=settlement.district_code,
            settlement_code=settlement.code,
            provider="open-meteo",
            provenance=DataProvenance.LIVE.value,
            observation_type="model_forecast",
            forecast_horizon_hours=72,
            dem_elevation_m=parsed["dem_elevation_m"],
            temperature_c=parsed["temperature_c"],
            apparent_temperature_c=parsed["apparent_temperature_c"],
            snowfall_cm=parsed["snowfall_cm"],
            snow_depth_m=parsed["snow_depth_m"],
            precipitation_mm=parsed["precipitation_mm"],
            wind_speed_kmh=parsed["wind_speed_kmh"],
            wind_gusts_kmh=parsed["wind_gusts_kmh"],
            freezing_level_m=parsed["freezing_level_m"],
            next_24h_snowfall_cm=parsed["next_24h_snowfall_cm"],
            next_24h_min_temp_c=parsed["next_24h_min_temp_c"],
            next_72h_snowfall_cm=parsed["next_72h_snowfall_cm"],
            valid_at=parsed["valid_at"],
            fetched_at=now,
            expires_at=expires_at,
            raw_metadata=parsed["raw_metadata"],
        )
        session.add(snapshot)
        synced.append(settlement.code)

    await append_audit_record(
        session,
        actor_user_id=actor.id if actor else None,
        actor_role=actor.role_enum.value if actor else "scheduler",
        action="weather.sync_completed",
        resource_type="district_weather",
        resource_id=district_code,
        district_code=district_code,
        provenance=DataProvenance.LIVE,
        payload={
            "provider": "open-meteo",
            "synced_count": len(synced),
            "failed_count": len(errors),
            "synced_settlements": synced,
        },
    )
    await session.commit()

    return WeatherSyncResponse(
        district_code=district_code,
        synced_count=len(synced),
        failed_count=len(errors),
        synced_settlements=synced,
        errors=errors,
        synced_at=now,
    )


async def get_latest_snapshot_map(
    session: AsyncSession,
    district_code: str,
) -> dict[str, WeatherSnapshot]:
    """Return latest WeatherSnapshot per settlement in a district via SQL window function."""
    ranked = (
        select(
            WeatherSnapshot.id.label("snap_id"),
            func.row_number()
            .over(
                partition_by=WeatherSnapshot.settlement_code,
                order_by=desc(WeatherSnapshot.fetched_at),
            )
            .label("rn"),
        )
        .where(WeatherSnapshot.district_code == district_code)
        .subquery()
    )
    stmt = select(WeatherSnapshot).join(ranked, WeatherSnapshot.id == ranked.c.snap_id).where(
        ranked.c.rn == 1
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {row.settlement_code: row for row in rows}


async def weather_scheduler_loop(stop_event: asyncio.Event) -> None:
    """Lightweight periodic Open-Meteo sync worker (no external broker required)."""
    settings = get_settings()
    interval_seconds = max(300, settings.weather_sync_interval_minutes * 60)
    logger.info(
        "Weather background scheduler started for %s (interval=%ss)",
        settings.default_district_code,
        interval_seconds,
    )
    while not stop_event.is_set():
        try:
            async with get_session_factory()() as session:
                res = await sync_district_weather(
                    session,
                    district_code=settings.default_district_code,
                )
                metrics_registry.record_scheduler_run(
                    success=res.failed_count == 0,
                    error=(
                        f"{res.failed_count} settlement forecasts failed"
                        if res.failed_count > 0
                        else None
                    ),
                )
                logger.info(
                    "Scheduled weather sync finished: synced=%d failed=%d",
                    res.synced_count,
                    res.failed_count,
                )
        except Exception as exc:  # noqa: BLE001
            metrics_registry.record_scheduler_run(success=False, error=type(exc).__name__)
            logger.exception("Scheduled weather sync encountered an error.")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue
