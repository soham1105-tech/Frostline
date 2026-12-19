"""Stage 3 TDD tests: Downloadable District Offline Pack API (maps, routes, contacts, weather)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.weather.models import WeatherSnapshot


@pytest.mark.asyncio
async def test_district_offline_pack_bundles_verified_geo_contacts_weather_and_tiles(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    # Seed a stale weather snapshot to verify offline pack preserves honest timestamps & freshness
    stale_time = datetime.now(UTC) - timedelta(hours=3)
    db_session.add(
        WeatherSnapshot(
            district_code="IN-HP-LS",
            settlement_code="LS-KEYLONG",
            provider="open-meteo",
            provenance="live",
            observation_type="model_forecast",
            forecast_horizon_hours=72,
            temperature_c=-7.4,
            snowfall_cm=1.8,
            wind_speed_kmh=22.0,
            freezing_level_m=3200.0,
            next_24h_snowfall_cm=14.0,
            valid_at=stale_time,
            fetched_at=stale_time,
            expires_at=stale_time + timedelta(hours=1),
            raw_metadata={},
        )
    )
    await db_session.commit()

    r = await client.get("/api/v1/geo/districts/IN-HP-LS/offline-pack")
    assert r.status_code == 200, r.text
    pack = r.json()

    assert pack["pack_version"] == "1.0"
    assert pack["district"]["code"] == "IN-HP-LS"
    assert len(pack["pack_sha256"]) == 64
    assert len(pack["settlements"]) >= 9
    assert len(pack["mountain_passes"]) >= 5
    assert len(pack["road_segments"]) >= 13
    assert len(pack["supply_depots"]) >= 3

    # Verified official emergency contacts & medical/relief reference points
    numbers = {c["phone"] for c in pack["emergency_contacts"]}
    assert "112" in numbers
    assert "1077" in numbers
    assert "108" in numbers
    assert all(c["provenance"] == "verified" for c in pack["emergency_contacts"])
    assert len(pack["emergency_facilities"]) >= 2

    # Last-known weather includes honest stale freshness & timestamps
    wx_by_code = {w["settlement_code"]: w for w in pack["latest_weather"]}
    assert wx_by_code["LS-KEYLONG"]["freshness_status"] == "stale"
    assert wx_by_code["LS-KEYLONG"]["fetched_at"] is not None
    assert wx_by_code["LS-LOSAR"]["freshness_status"] == "unavailable"

    # Essential map tile manifest bounded for low-end Android storage
    tiles = pack["map_tile_manifest"]
    assert 8 <= len(tiles["tile_urls"]) <= 80
    assert tiles["cache_name"] == "frostline-topo-tiles-cache"

    # Unknown district returns 404
    assert (await client.get("/api/v1/geo/districts/UNKNOWN-99/offline-pack")).status_code == 404
