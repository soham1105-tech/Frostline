"""Weather ingestion, freshness classification, history queries, and scheduler."""

from __future__ import annotations

import asyncio
import logging
import zlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.core.config import get_settings
from frostline.core.metrics import metrics_registry
from frostline.core.provenance import DataProvenance
from frostline.db.models import District, User
from frostline.db.session import get_session_factory
from frostline.events.broker import operational_broker
from frostline.events.models import EventSeverity
from frostline.events.publisher import enqueue_domain_event
from frostline.geospatial.models import Settlement
from frostline.weather import open_meteo
from frostline.weather.models import WeatherSnapshot
from frostline.weather.schemas import (
    FreshnessStatus,
    ScheduledWeatherSyncResponse,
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


_WEATHER_LOCK_NAMESPACE = 0x46525758  # ASCII "FRWX"


def district_weather_lock_id(district_code: str) -> int:
    """Deterministic PostgreSQL 64-bit signed advisory lock key per district."""
    digest = zlib.crc32(district_code.encode("utf-8")) & 0xFFFFFFFF
    return (_WEATHER_LOCK_NAMESPACE << 32) | digest


async def detect_stale_weather_settlements(
    session: AsyncSession,
    *,
    district_code: str,
    now: datetime | None = None,
) -> list[str]:
    """Identify settlements whose latest forecast is stale or expired."""
    settings = get_settings()
    ref_time = now or datetime.now(UTC)
    settlements = (
        await session.execute(
            select(Settlement.code)
            .where(Settlement.district_code == district_code)
            .order_by(Settlement.code.asc())
        )
    ).scalars().all()
    latest_map = await get_latest_snapshot_map(session, district_code)

    stale_codes: list[str] = []
    for code in settlements:
        snap = latest_map.get(code)
        if snap is None:
            continue
        freshness, _ = classify_freshness(
            snap.fetched_at,
            now=ref_time,
            fresh_minutes=settings.weather_fresh_minutes,
            stale_minutes=settings.weather_stale_minutes,
        )
        if freshness in {FreshnessStatus.STALE, FreshnessStatus.EXPIRED}:
            stale_codes.append(code)
    return stale_codes


async def sync_district_weather(
    session: AsyncSession,
    *,
    district_code: str,
    settlement_codes: list[str] | None = None,
    actor: User | None = None,
    use_advisory_lock: bool = False,
) -> WeatherSyncResponse:
    """Fetch Open-Meteo forecasts for district settlements and append immutable snapshots."""
    settings = get_settings()
    now = datetime.now(UTC)

    if use_advisory_lock:
        lock_id = district_weather_lock_id(district_code)
        acquired = bool(
            (
                await session.execute(
                    text("SELECT pg_try_advisory_xact_lock(:k)"), {"k": lock_id}
                )
            ).scalar_one()
        )
        if not acquired:
            stale_codes = await detect_stale_weather_settlements(
                session, district_code=district_code, now=now
            )
            if stale_codes:
                stale_evt = await enqueue_domain_event(
                    session,
                    event_type="weather.stale_detected",
                    district_code=district_code,
                    aggregate_type="district_weather",
                    aggregate_id=district_code,
                    severity=EventSeverity.WARNING,
                    provenance=DataProvenance.LIVE,
                    actor_user_id=actor.id if actor else None,
                    payload={
                        "stale_settlements": stale_codes,
                        "stale_count": len(stale_codes),
                        "reason": "sync_skipped_due_to_active_lock",
                    },
                )
                await session.commit()
                operational_broker.notify(district_code, stale_evt.sequence_no)
            logger.info(
                "Weather sync skipped for %s: advisory lock held by another worker.",
                district_code,
            )
            return WeatherSyncResponse(
                district_code=district_code,
                synced_count=0,
                failed_count=0,
                synced_settlements=[],
                errors=[],
                synced_at=now,
                skipped_locked=True,
                stale_settlements_count=len(stale_codes),
            )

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
    wx_evt = await enqueue_domain_event(
        session,
        event_type="weather.updated",
        district_code=district_code,
        aggregate_type="district_weather",
        aggregate_id=district_code,
        severity=EventSeverity.WARNING if errors else EventSeverity.INFO,
        provenance=DataProvenance.LIVE,
        actor_user_id=actor.id if actor else None,
        payload={
            "provider": "open-meteo",
            "synced_count": len(synced),
            "failed_count": len(errors),
            "synced_settlements": synced,
        },
    )
    await session.flush()
    stale_after = await detect_stale_weather_settlements(
        session, district_code=district_code, now=now
    )
    if stale_after:
        await enqueue_domain_event(
            session,
            event_type="weather.stale_detected",
            district_code=district_code,
            aggregate_type="district_weather",
            aggregate_id=district_code,
            severity=EventSeverity.WARNING,
            provenance=DataProvenance.LIVE,
            actor_user_id=actor.id if actor else None,
            payload={
                "stale_settlements": stale_after,
                "stale_count": len(stale_after),
                "reason": "post_sync_freshness_audit",
            },
        )
    await session.commit()
    operational_broker.notify(district_code, wx_evt.sequence_no)

    return WeatherSyncResponse(
        district_code=district_code,
        synced_count=len(synced),
        failed_count=len(errors),
        synced_settlements=synced,
        errors=errors,
        synced_at=now,
        skipped_locked=False,
        stale_settlements_count=len(stale_after),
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


async def sync_all_active_districts_weather(
    session: AsyncSession,
    *,
    actor: User | None = None,
    trigger_source: str = "eventbridge_scheduler",
) -> ScheduledWeatherSyncResponse:
    """Advisory-locked multi-district weather sync for EventBridge Scheduler & worker runs."""
    now = datetime.now(UTC)
    active_codes = list(
        (
            await session.execute(
                select(District.code)
                .where(District.is_active.is_(True))
                .order_by(District.code.asc())
            )
        )
        .scalars()
        .all()
    )

    district_results: list[WeatherSyncResponse] = []
    for code in active_codes:
        try:
            res = await sync_district_weather(
                session,
                district_code=code,
                actor=actor,
                use_advisory_lock=True,
            )
            district_results.append(res)
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            logger.exception("Scheduled weather sync failed for active district %s", code)
            district_results.append(
                WeatherSyncResponse(
                    district_code=code,
                    synced_count=0,
                    failed_count=1,
                    synced_settlements=[],
                    errors=[WeatherSyncErrorItem(settlement_code="*", error=str(exc)[:240])],
                    synced_at=datetime.now(UTC),
                    skipped_locked=False,
                    stale_settlements_count=0,
                )
            )

    total_synced = sum(r.synced_count for r in district_results)
    total_failed = sum(r.failed_count for r in district_results)
    total_skipped = sum(1 for r in district_results if r.skipped_locked)
    total_stale = sum(r.stale_settlements_count for r in district_results)

    metrics_registry.record_scheduler_run(
        success=total_failed == 0,
        error=f"{total_failed} settlement forecasts failed" if total_failed > 0 else None,
    )

    return ScheduledWeatherSyncResponse(
        trigger_source=trigger_source,
        active_districts_count=len(active_codes),
        total_synced=total_synced,
        total_failed=total_failed,
        total_skipped_locked=total_skipped,
        total_stale_settlements=total_stale,
        executed_at=now,
        districts=district_results,
    )


async def weather_scheduler_loop(stop_event: asyncio.Event) -> None:
    """Single-leader local dev scheduler loop (disabled in production; use EventBridge)."""
    settings = get_settings()
    interval_seconds = max(300, settings.weather_sync_interval_minutes * 60)
    logger.info(
        "In-process weather scheduler started in single-leader mode (interval=%ss)",
        interval_seconds,
    )
    while not stop_event.is_set():
        try:
            async with get_session_factory()() as session:
                summary = await sync_all_active_districts_weather(
                    session, trigger_source="inprocess_dev_scheduler"
                )
                logger.info(
                    "Scheduled weather sync finished: districts=%d synced=%d failed=%d locked=%d",
                    summary.active_districts_count,
                    summary.total_synced,
                    summary.total_failed,
                    summary.total_skipped_locked,
                )
        except Exception as exc:  # noqa: BLE001
            metrics_registry.record_scheduler_run(success=False, error=type(exc).__name__)
            logger.exception("Scheduled weather sync encountered an error.")

        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval_seconds)
        except TimeoutError:
            continue
