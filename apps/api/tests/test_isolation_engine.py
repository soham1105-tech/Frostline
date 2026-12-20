"""TDD tests for deterministic explainable Winter Isolation Risk Engine."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_isolation_methodology_exposes_weights_and_thresholds(
    client: AsyncClient,
) -> None:
    resp = await client.get("/api/v1/isolation/methodology")
    assert resp.status_code == 200
    body = resp.json()
    weights = body["weights"]
    assert pytest.approx(sum(weights.values()), rel=1e-6) == 1.0
    assert set(weights.keys()) == {
        "weather_severity",
        "terrain_exposure",
        "road_connectivity",
        "population_vulnerability",
    }
    assert body["risk_bands"]["critical_min"] == 75.0
    assert body["survival_thresholds_days"]["critical_max"] == 3.0


@pytest.mark.asyncio
async def test_isolation_engine_exposes_missing_data_without_fabricating_inputs(
    client: AsyncClient,
) -> None:
    # With no weather synced, no demographics recorded, and unknown road statuses:
    # engine must still return transparent scores with low confidence and explicit limitations.
    resp = await client.get("/api/v1/isolation/districts/IN-HP-LS/rankings")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 9

    for item in items:
        assert 0.0 <= item["risk_score"] <= 100.0
        assert item["provenance"] == "estimated"
        assert item["confidence"] < 0.6
        assert any("weather" in lim.lower() for lim in item["data_limitations"])
        assert any(
            "population" in lim.lower() or "demographic" in lim.lower()
            for lim in item["data_limitations"]
        )
        assert len(item["factor_contributions"]) == 4
        # Weighted contributions must sum accurately to risk_score
        total = sum(f["weighted_contribution"] for f in item["factor_contributions"])
        assert item["risk_score"] == pytest.approx(total, abs=0.15)


@pytest.mark.asyncio
async def test_severe_weather_and_pass_closure_increase_isolation_risk_and_persist_assessment(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frostline.weather import open_meteo

    async def severe_storm_forecast(lat: float, lon: float, elevation_m: int | None = None):
        return {
            "latitude": lat,
            "longitude": lon,
            "elevation": float(elevation_m or 4000),
            "timezone": "UTC",
            "current": {
                "time": "2026-12-17T06:00",
                "temperature_2m": -18.5,
                "apparent_temperature": -28.0,
                "precipitation": 8.0,
                "snowfall": 6.5,
                "wind_speed_10m": 42.0,
                "wind_gusts_10m": 68.0,
            },
            "hourly": {
                "time": [f"2026-12-17T{h:02d}:00" for h in range(24)],
                "temperature_2m": [-18.5] * 24,
                "apparent_temperature": [-28.0] * 24,
                "precipitation": [3.0] * 24,
                "snowfall": [2.2] * 24,  # 52.8 cm in 24h
                "snow_depth": [1.4] * 24,
                "wind_speed_10m": [42.0] * 24,
                "wind_gusts_10m": [68.0] * 24,
                "freezing_level_height": [1900.0] * 24,
            },
        }

    monkeypatch.setattr(open_meteo, "fetch_open_meteo_forecast", severe_storm_forecast)

    # Record verified demographics for Losar (high-altitude Spiti village)
    demo_resp = await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/demographics",
        json={
            "total_population": 320,
            "households": 72,
            "elderly_count": 58,
            "children_under_5_count": 28,
            "persons_with_disabilities_count": 12,
            "pregnant_or_lactating_count": 8,
            "chronic_medical_dependent_count": 14,
            "provenance": "verified",
            "source": "Gram Panchayat Losar Winter Household Register",
        },
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert demo_resp.status_code == 200

    # Sync severe weather for Losar
    sync_resp = await client.post(
        "/api/v1/weather/sync",
        json={"district_code": "IN-HP-LS", "settlement_codes": ["LS-LOSAR"]},
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert sync_resp.status_code == 200

    # Baseline evaluation with passes open/unknown
    baseline = await client.get("/api/v1/isolation/settlements/LS-LOSAR/explain")
    assert baseline.status_code == 200
    base_score = baseline.json()["risk_score"]
    assert base_score >= 60.0
    assert baseline.json()["confidence"] >= 0.75

    # Close Kunzum Pass AND Losar-Kaza segment -> Losar becomes completely cut off from all depots!
    await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "BRO Advisory",
        },
        headers=make_auth_headers(seeded_users["commander"]),
    )
    await client.patch(
        "/api/v1/geo/roads/SEG-LOSAR-KAZA/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "BRO Advisory",
        },
        headers=make_auth_headers(seeded_users["commander"]),
    )

    # Citizen cannot persist an official evaluation snapshot
    denied = await client.post(
        "/api/v1/isolation/districts/IN-HP-LS/evaluate",
        headers=make_auth_headers(seeded_users["citizen"]),
    )
    assert denied.status_code == 403

    # Commander runs and persists official evaluation
    eval_resp = await client.post(
        "/api/v1/isolation/districts/IN-HP-LS/evaluate",
        headers=make_auth_headers(seeded_users["commander"]),
    )
    assert eval_resp.status_code == 200
    by_code = {item["settlement_code"]: item for item in eval_resp.json()["items"]}
    losar = by_code["LS-LOSAR"]
    assert losar["risk_score"] > base_score
    assert losar["risk_band"] == "critical"
    assert losar["isolation_likelihood"] == "imminent"
    deps = set(losar["critical_road_dependencies"])
    assert "PASS-KUNZUM" in deps or "SEG-LOSAR-KAZA" in deps
