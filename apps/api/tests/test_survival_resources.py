"""TDD tests for Survival Resource Engine, thermal burn rates, and inventory provenance."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_survival_assessment_refuses_to_fabricate_when_demographics_or_stock_missing(
    client: AsyncClient,
) -> None:
    resp = await client.get("/api/v1/resources/settlements/LS-KIBBER/survival")
    assert resp.status_code == 200
    body = resp.json()
    assert body["settlement_code"] == "LS-KIBBER"
    assert body["overall_status"] == "insufficient_data"
    assert "demographics" in body["missing_inputs"]
    assert all(cat["shortage_status"] == "insufficient_data" for cat in body["categories"])


@pytest.mark.asyncio
async def test_demographics_validation_rejects_impossible_vulnerable_counts(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    bad = await client.put(
        "/api/v1/resources/settlements/LS-KIBBER/demographics",
        json={
            "total_population": 100,
            "households": 25,
            "elderly_count": 120,  # exceeds total_population
            "children_under_5_count": 10,
            "persons_with_disabilities_count": 5,
            "pregnant_or_lactating_count": 2,
            "chronic_medical_dependent_count": 4,
            "provenance": "verified",
            "source": "Invalid test payload",
        },
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_temperature_adjusted_burn_rates_and_shortage_detection(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frostline.weather import open_meteo

    # Seed verified demographics for Kibber (200 residents, 40 households)
    demo = await client.put(
        "/api/v1/resources/settlements/LS-KIBBER/demographics",
        json={
            "total_population": 200,
            "households": 40,
            "elderly_count": 30,
            "children_under_5_count": 20,
            "persons_with_disabilities_count": 8,
            "pregnant_or_lactating_count": 4,
            "chronic_medical_dependent_count": 10,
            "provenance": "verified",
            "source": "Kibber Panchayat Roll",
        },
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert demo.status_code == 200

    # Record verified stockpiles:
    # Food: 0.65 kg/person/day * 200 = 130 kg/day -> 260 kg = 2.0 days (critical)
    # Water: 15 L/person/day * 200 = 3000 L/day -> 15000 L = 5.0 days (warning)
    # Heating fuel: 40 households * 12 kWh/day = 480 kWh/day at 0C; colder temp increases burn!
    # Medicine: 600 patient_days
    inv = await client.put(
        "/api/v1/resources/settlements/LS-KIBBER/inventory",
        json={
            "items": [
                {"category": "food", "quantity": 260.0, "unit": "kg"},
                {"category": "drinking_water", "quantity": 15000.0, "unit": "liters"},
                {"category": "heating_fuel", "quantity": 4800.0, "unit": "kwh_equiv"},
                {"category": "essential_medicine", "quantity": 600.0, "unit": "patient_days"},
            ],
            "provenance": "verified",
            "source": "Kibber Civil Supplies Stock Verification",
            "reason": "Pre-winter inventory audit",
        },
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert inv.status_code == 200

    # Mild 0°C baseline weather
    async def mild_weather(lat: float, lon: float, elevation_m: int | None = None):
        return {
            "latitude": lat,
            "longitude": lon,
            "elevation": 4270.0,
            "timezone": "UTC",
            "current": {
                "time": "2026-12-17T06:00",
                "temperature_2m": 0.0,
                "apparent_temperature": -2.0,
                "precipitation": 0.0,
                "snowfall": 0.0,
                "wind_speed_10m": 8.0,
                "wind_gusts_10m": 12.0,
            },
            "hourly": {
                "time": ["2026-12-17T06:00"],
                "temperature_2m": [0.0],
                "apparent_temperature": [-2.0],
                "precipitation": [0.0],
                "snowfall": [0.0],
                "snow_depth": [0.2],
                "wind_speed_10m": [8.0],
                "wind_gusts_10m": [12.0],
                "freezing_level_height": [4300.0],
            },
        }

    monkeypatch.setattr(open_meteo, "fetch_open_meteo_forecast", mild_weather)
    await client.post(
        "/api/v1/weather/sync",
        json={"district_code": "IN-HP-LS", "settlement_codes": ["LS-KIBBER"]},
        headers=make_auth_headers(seeded_users["field_responder"]),
    )

    mild_resp = await client.get("/api/v1/resources/settlements/LS-KIBBER/survival")
    assert mild_resp.status_code == 200
    mild_cats = {c["category"]: c for c in mild_resp.json()["categories"]}
    assert mild_cats["food"]["days_of_supply_remaining"] == pytest.approx(2.0, rel=1e-2)
    assert mild_cats["food"]["shortage_status"] == "critical"
    assert mild_cats["drinking_water"]["days_of_supply_remaining"] == pytest.approx(5.0, rel=1e-2)
    assert mild_cats["drinking_water"]["shortage_status"] == "warning"
    assert mild_cats["drinking_water"]["freeze_risk"] is False
    mild_fuel_days = mild_cats["heating_fuel"]["days_of_supply_remaining"]
    assert mild_fuel_days == pytest.approx(10.0, rel=1e-2)

    # Extreme -20°C cold snap MUST increase heating burn, drop DoSR, and flag water freeze risk
    async def extreme_cold(lat: float, lon: float, elevation_m: int | None = None):
        return {
            "latitude": lat,
            "longitude": lon,
            "elevation": 4270.0,
            "timezone": "UTC",
            "current": {
                "time": "2026-12-17T07:00",
                "temperature_2m": -20.0,
                "apparent_temperature": -31.0,
                "precipitation": 0.0,
                "snowfall": 0.0,
                "wind_speed_10m": 28.0,
                "wind_gusts_10m": 45.0,
            },
            "hourly": {
                "time": ["2026-12-17T07:00"],
                "temperature_2m": [-20.0],
                "apparent_temperature": [-31.0],
                "precipitation": [0.0],
                "snowfall": [0.0],
                "snow_depth": [0.8],
                "wind_speed_10m": [28.0],
                "wind_gusts_10m": [45.0],
                "freezing_level_height": [1800.0],
            },
        }

    monkeypatch.setattr(open_meteo, "fetch_open_meteo_forecast", extreme_cold)
    await client.post(
        "/api/v1/weather/sync",
        json={"district_code": "IN-HP-LS", "settlement_codes": ["LS-KIBBER"]},
        headers=make_auth_headers(seeded_users["field_responder"]),
    )

    cold_resp = await client.get("/api/v1/resources/settlements/LS-KIBBER/survival")
    assert cold_resp.status_code == 200
    cold_cats = {c["category"]: c for c in cold_resp.json()["categories"]}
    assert cold_cats["heating_fuel"]["thermal_multiplier"] > 1.5
    assert cold_cats["heating_fuel"]["days_of_supply_remaining"] < mild_fuel_days
    assert cold_cats["drinking_water"]["freeze_risk"] is True
    assert cold_cats["food"]["estimated_critical_at"] is not None
    assert cold_cats["food"]["estimated_depletion_at"] is not None
