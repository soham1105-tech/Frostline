"""TDD tests for vulnerability prioritization and connectivity-aware depot staging intelligence."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_priority_ranking_and_staging_respect_road_closures_and_human_approval_boundary(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    headers = make_auth_headers(seeded_users["commander"])

    # Record demographics for Losar (higher vulnerability) and Sissu (lower vulnerability)
    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/demographics",
        json={
            "total_population": 300,
            "households": 65,
            "elderly_count": 70,
            "children_under_5_count": 35,
            "persons_with_disabilities_count": 15,
            "pregnant_or_lactating_count": 10,
            "chronic_medical_dependent_count": 20,
            "provenance": "verified",
            "source": "Losar Winter Roll",
        },
        headers=headers,
    )
    await client.put(
        "/api/v1/resources/settlements/LS-SISSU/demographics",
        json={
            "total_population": 300,
            "households": 65,
            "elderly_count": 12,
            "children_under_5_count": 8,
            "persons_with_disabilities_count": 2,
            "pregnant_or_lactating_count": 2,
            "chronic_medical_dependent_count": 2,
            "provenance": "verified",
            "source": "Sissu Winter Roll",
        },
        headers=headers,
    )

    # Give Losar critical low food (~1 day) and Sissu comfortable food (~15 days)
    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/inventory",
        json={
            "items": [
                {"category": "food", "quantity": 200.0, "unit": "kg"},
                {"category": "heating_fuel", "quantity": 1000.0, "unit": "kwh_equiv"},
            ],
            "provenance": "verified",
            "source": "Losar Depot Audit",
        },
        headers=headers,
    )
    await client.put(
        "/api/v1/resources/settlements/LS-SISSU/inventory",
        json={
            "items": [
                {"category": "food", "quantity": 3000.0, "unit": "kg"},
                {"category": "heating_fuel", "quantity": 15000.0, "unit": "kwh_equiv"},
            ],
            "provenance": "verified",
            "source": "Sissu Depot Audit",
        },
        headers=headers,
    )

    # Stock Kaza Depot (Spiti) and Keylong Depot (Lahaul)
    await client.put(
        "/api/v1/resources/depots/DEPOT-KAZA/inventory",
        json={
            "items": [
                {"category": "food", "quantity": 5000.0, "unit": "kg"},
                {"category": "heating_fuel", "quantity": 20000.0, "unit": "kwh_equiv"},
            ],
            "provenance": "verified",
            "source": "Kaza Civil Supplies Ledger",
        },
        headers=headers,
    )
    await client.put(
        "/api/v1/resources/depots/DEPOT-KEYLONG/inventory",
        json={
            "items": [
                {"category": "food", "quantity": 8000.0, "unit": "kg"},
                {"category": "heating_fuel", "quantity": 30000.0, "unit": "kwh_equiv"},
            ],
            "provenance": "verified",
            "source": "Keylong Civil Supplies Ledger",
        },
        headers=headers,
    )

    # Close Kunzum Pass so Lahaul depot (Keylong) cannot serve Spiti (Losar)
    await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "BRO Bulletin",
        },
        headers=headers,
    )

    # Priority rankings must place Losar ahead of Sissu
    prio_resp = await client.get("/api/v1/resources/districts/IN-HP-LS/priorities")
    assert prio_resp.status_code == 200
    prio_items = prio_resp.json()["items"]
    by_code = {p["settlement_code"]: p for p in prio_items}
    assert by_code["LS-LOSAR"]["priority_score"] > by_code["LS-SISSU"]["priority_score"]
    assert by_code["LS-LOSAR"]["vulnerable_population_count"] == 150

    # Staging plan must route Losar resupply ONLY from reachable DEPOT-KAZA (not closed Keylong)
    # and explicitly distinguish recommendation from an operational dispatch order.
    plan_resp = await client.get(
        "/api/v1/resources/districts/IN-HP-LS/staging-plan",
        params={"target_days": 14},
        headers=headers,
    )
    assert plan_resp.status_code == 200
    plan = plan_resp.json()
    assert plan["decision_status"] == "recommendation_only"
    assert plan["requires_human_approval"] is True
    assert "human" in plan["advisory_notice"].lower()

    losar_recs = [r for r in plan["recommendations"] if r["settlement_code"] == "LS-LOSAR"]
    assert len(losar_recs) >= 1
    food_rec = next(r for r in losar_recs if r["category"] == "food")
    assert food_rec["source_depot_code"] == "DEPOT-KAZA"
    assert food_rec["recommended_quantity"] > 0
    assert food_rec["route_passable"] is True
    assert food_rec["route_distance_km"] > 0
