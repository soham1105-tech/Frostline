"""TDD tests for Open-Meteo elevation-aware weather pipeline, freshness, and forecast separation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.db.models import User

SAMPLE_OPEN_METEO_PAYLOAD = {
    "latitude": 32.5708,
    "longitude": 77.0317,
    "elevation": 3118.0,
    "timezone": "UTC",
    "current": {
        "time": "2026-12-17T03:00",
        "temperature_2m": -6.4,
        "apparent_temperature": -11.2,
        "precipitation": 1.2,
        "snowfall": 0.9,
        "wind_speed_10m": 18.5,
        "wind_gusts_10m": 31.0,
    },
    "hourly": {
        "time": [
            "2026-12-17T03:00",
            "2026-12-17T04:00",
            "2026-12-17T05:00",
            "2026-12-17T06:00",
        ],
        "temperature_2m": [-6.4, -7.1, -8.0, -5.2],
        "apparent_temperature": [-11.2, -12.0, -13.1, -9.8],
        "precipitation": [1.2, 1.5, 0.8, 0.4],
        "snowfall": [0.9, 1.4, 0.7, 0.3],
        "snow_depth": [0.42, 0.43, 0.44, 0.44],
        "wind_speed_10m": [18.5, 22.0, 24.5, 16.0],
        "wind_gusts_10m": [31.0, 38.0, 41.0, 27.0],
        "freezing_level_height": [2450.0, 2380.0, 2310.0, 2520.0],
    },
}


@pytest.mark.asyncio
async def test_weather_latest_reports_unavailable_before_any_sync(
    client: AsyncClient,
) -> None:
    resp = await client.get("/api/v1/weather/districts/IN-HP-LS/latest")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) >= 9
    assert all(item["freshness_status"] == "unavailable" for item in items)
    assert all(item["latest_snapshot"] is None for item in items)


@pytest.mark.asyncio
async def test_weather_sync_separates_forecast_from_observations_and_tracks_history_and_staleness(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frostline.weather import open_meteo
    from frostline.weather.models import WeatherSnapshot

    async def fake_fetch_open_meteo(lat: float, lon: float, elevation_m: int | None = None):
        return {**SAMPLE_OPEN_METEO_PAYLOAD, "latitude": lat, "longitude": lon}

    monkeypatch.setattr(open_meteo, "fetch_open_meteo_forecast", fake_fetch_open_meteo)

    # Citizen cannot trigger district weather sync
    denied = await client.post(
        "/api/v1/weather/sync",
        json={"district_code": "IN-HP-LS", "settlement_codes": ["LS-KEYLONG"]},
        headers=make_auth_headers(seeded_users["citizen"]),
    )
    assert denied.status_code == 403

    # Responder triggers sync for Keylong
    sync_resp = await client.post(
        "/api/v1/weather/sync",
        json={"district_code": "IN-HP-LS", "settlement_codes": ["LS-KEYLONG"]},
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert sync_resp.status_code == 200
    sync_body = sync_resp.json()
    assert sync_body["synced_count"] == 1
    assert sync_body["failed_count"] == 0

    latest_resp = await client.get("/api/v1/weather/districts/IN-HP-LS/latest")
    assert latest_resp.status_code == 200
    by_code = {item["settlement_code"]: item for item in latest_resp.json()["items"]}
    keylong = by_code["LS-KEYLONG"]
    assert keylong["freshness_status"] == "fresh"
    snap = keylong["latest_snapshot"]
    assert snap is not None
    assert snap["provenance"] == "live"
    assert snap["provider"] == "open-meteo"
    # Never claim a forecast/model analysis is a ground-station observed measurement
    assert snap["observation_type"] == "model_forecast"
    assert snap["is_forecast"] is True
    assert snap["dem_elevation_m"] == 3118.0
    assert snap["temperature_c"] == -6.4
    assert snap["freezing_level_m"] == 2450.0
    assert snap["next_24h_snowfall_cm"] == pytest.approx(3.3, rel=1e-2)
    assert snap["next_24h_min_temp_c"] == -8.0

    # Second sync appends history rather than overwriting
    await client.post(
        "/api/v1/weather/sync",
        json={"district_code": "IN-HP-LS", "settlement_codes": ["LS-KEYLONG"]},
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    hist_resp = await client.get("/api/v1/weather/settlements/LS-KEYLONG/history")
    assert hist_resp.status_code == 200
    assert len(hist_resp.json()["items"]) == 2

    # Age snapshot by 2 hours -> must report 'stale'
    two_hours_ago = datetime.now(UTC) - timedelta(hours=2)
    await db_session.execute(
        update(WeatherSnapshot)
        .where(WeatherSnapshot.settlement_code == "LS-KEYLONG")
        .values(fetched_at=two_hours_ago, expires_at=two_hours_ago + timedelta(minutes=60))
    )
    await db_session.commit()

    stale_resp = await client.get("/api/v1/weather/districts/IN-HP-LS/latest")
    stale_keylong = {
        item["settlement_code"]: item for item in stale_resp.json()["items"]
    }["LS-KEYLONG"]
    assert stale_keylong["freshness_status"] == "stale"
    assert stale_keylong["age_minutes"] >= 115

    # Age snapshot by 8 hours -> must report 'expired'
    eight_hours_ago = datetime.now(UTC) - timedelta(hours=8)
    await db_session.execute(
        update(WeatherSnapshot)
        .where(WeatherSnapshot.settlement_code == "LS-KEYLONG")
        .values(fetched_at=eight_hours_ago, expires_at=eight_hours_ago + timedelta(minutes=60))
    )
    await db_session.commit()

    expired_resp = await client.get("/api/v1/weather/districts/IN-HP-LS/latest")
    expired_keylong = {
        item["settlement_code"]: item for item in expired_resp.json()["items"]
    }["LS-KEYLONG"]
    assert expired_keylong["freshness_status"] == "expired"
