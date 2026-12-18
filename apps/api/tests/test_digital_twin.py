"""TDD tests for deterministic Winter Digital Twin, strict synthetic separation, and comparison."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_digital_twin_simulates_storm_without_mutating_real_state_and_is_reproducible(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    headers = make_auth_headers(seeded_users["commander"])

    # Seed verified real operational baseline for Losar & Kaza
    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/demographics",
        json={
            "total_population": 300,
            "households": 60,
            "elderly_count": 50,
            "children_under_5_count": 25,
            "persons_with_disabilities_count": 10,
            "pregnant_or_lactating_count": 5,
            "chronic_medical_dependent_count": 10,
            "provenance": "verified",
            "source": "Losar Panchayat Roll",
        },
        headers=headers,
    )
    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/inventory",
        json={
            "items": [
                {"category": "food", "quantity": 900.0, "unit": "kg"},
                {"category": "heating_fuel", "quantity": 3600.0, "unit": "kwh_equiv"},
            ],
            "provenance": "verified",
            "source": "Losar Stock Register",
        },
        headers=headers,
    )

    # Citizen cannot execute/persist Digital Twin simulations
    denied = await client.post(
        "/api/v1/twin/scenarios",
        json={
            "district_code": "IN-HP-LS",
            "name": "Unauthorized Run",
            "duration_hours": 72,
            "snowfall_24h_cm_override": 45.0,
            "temperature_delta_c": -18.0,
            "wind_gusts_kmh_override": 65.0,
            "closed_pass_codes": ["PASS-KUNZUM"],
            "closed_road_codes": ["SEG-LOSAR-KAZA"],
        },
        headers=make_auth_headers(seeded_users["citizen"]),
    )
    assert denied.status_code == 403

    payload = {
        "district_code": "IN-HP-LS",
        "name": "72h Western Disturbance + Kunzum & Spiti Link Closure",
        "description": "Severe snowfall isolating Losar for 3 days.",
        "duration_hours": 72,
        "snowfall_24h_cm_override": 45.0,
        "temperature_delta_c": -18.0,
        "wind_gusts_kmh_override": 65.0,
        "closed_pass_codes": ["PASS-KUNZUM"],
        "closed_road_codes": ["SEG-LOSAR-KAZA"],
    }

    run1_resp = await client.post("/api/v1/twin/scenarios", json=payload, headers=headers)
    assert run1_resp.status_code == 201
    run1 = run1_resp.json()
    assert run1["provenance"] == "synthetic"
    assert run1["is_simulated"] is True
    assert run1["scenario_hash"]
    assert "LS-LOSAR" in run1["diff_summary"]["newly_isolated_settlements"]

    losar = next(s for s in run1["settlement_results"] if s["settlement_code"] == "LS-LOSAR")
    assert losar["scenario_risk_score"] > losar["baseline_risk_score"]
    assert losar["baseline_reachable"] is True
    assert losar["scenario_reachable"] is False
    assert losar["scenario_min_days_of_supply"] < losar["baseline_min_days_of_supply"]
    assert len(losar["timesteps"]) == 3  # 72h -> 3 daily timesteps

    # Reproducibility: identical scenario produces identical deterministic hash and scores
    run2_resp = await client.post("/api/v1/twin/scenarios", json=payload, headers=headers)
    assert run2_resp.status_code == 201
    run2 = run2_resp.json()
    assert run2["scenario_hash"] == run1["scenario_hash"]
    assert run2["diff_summary"] == run1["diff_summary"]

    # CRITICAL: Real operational DB records MUST NOT have been modified by the simulation!
    passes_resp = await client.get("/api/v1/geo/districts/IN-HP-LS/passes")
    kunzum = next(p for p in passes_resp.json()["items"] if p["code"] == "PASS-KUNZUM")
    assert kunzum["operational_status"] == "unknown"

    surv_resp = await client.get("/api/v1/resources/settlements/LS-LOSAR/survival")
    food_cat = next(c for c in surv_resp.json()["categories"] if c["category"] == "food")
    assert food_cat["current_quantity"] == 900.0


@pytest.mark.asyncio
async def test_digital_twin_multi_scenario_comparison_quantifies_prepositioning_benefit(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    headers = make_auth_headers(seeded_users["commander"])

    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/demographics",
        json={
            "total_population": 300,
            "households": 60,
            "elderly_count": 40,
            "children_under_5_count": 20,
            "persons_with_disabilities_count": 8,
            "pregnant_or_lactating_count": 4,
            "chronic_medical_dependent_count": 8,
            "provenance": "verified",
            "source": "Losar Roll",
        },
        headers=headers,
    )
    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/inventory",
        json={
            "items": [
                {"category": "food", "quantity": 800.0, "unit": "kg"},
                {"category": "heating_fuel", "quantity": 2500.0, "unit": "kwh_equiv"},
            ],
            "provenance": "verified",
            "source": "Losar Stock",
        },
        headers=headers,
    )

    # Scenario A: No pre-positioning
    resp_a = await client.post(
        "/api/v1/twin/scenarios",
        json={
            "district_code": "IN-HP-LS",
            "name": "Storm Without Pre-Positioning",
            "duration_hours": 120,
            "snowfall_24h_cm_override": 40.0,
            "temperature_delta_c": -20.0,
            "wind_gusts_kmh_override": 60.0,
            "closed_pass_codes": ["PASS-KUNZUM"],
            "closed_road_codes": ["SEG-LOSAR-KAZA"],
        },
        headers=headers,
    )
    assert resp_a.status_code == 201
    run_a = resp_a.json()

    # Scenario B: Same storm WITH pre-positioned food & heating fuel in Losar
    resp_b = await client.post(
        "/api/v1/twin/scenarios",
        json={
            "district_code": "IN-HP-LS",
            "name": "Storm With Pre-Positioned Winter Buffer",
            "duration_hours": 120,
            "snowfall_24h_cm_override": 40.0,
            "temperature_delta_c": -20.0,
            "wind_gusts_kmh_override": 60.0,
            "closed_pass_codes": ["PASS-KUNZUM"],
            "closed_road_codes": ["SEG-LOSAR-KAZA"],
            "prepositioned_supplies": [
                {"settlement_code": "LS-LOSAR", "category": "food", "added_quantity": 2500.0},
                {
                    "settlement_code": "LS-LOSAR",
                    "category": "heating_fuel",
                    "added_quantity": 15000.0,
                },
            ],
        },
        headers=headers,
    )
    assert resp_b.status_code == 201
    run_b = resp_b.json()

    cmp_resp = await client.get(
        "/api/v1/twin/scenarios/compare",
        params={"run_ids": f"{run_a['id']},{run_b['id']}"},
        headers=headers,
    )
    assert cmp_resp.status_code == 200
    cmp_body = cmp_resp.json()
    assert cmp_body["provenance"] == "synthetic"
    assert cmp_body["is_simulated"] is True
    assert len(cmp_body["scenarios"]) == 2

    losar_cmp = next(
        row for row in cmp_body["settlement_comparison"] if row["settlement_code"] == "LS-LOSAR"
    )
    dosr_a = losar_cmp["by_run"][run_a["id"]]["scenario_min_days_of_supply"]
    dosr_b = losar_cmp["by_run"][run_b["id"]]["scenario_min_days_of_supply"]
    assert dosr_b > dosr_a
