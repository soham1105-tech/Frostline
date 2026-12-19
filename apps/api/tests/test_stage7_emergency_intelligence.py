"""Stage 7 TDD tests: Geospatial Risk, Blocked-Road Detection, Evacuation & Allocation."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

from frostline.db.models import User


def test_deterministic_incident_classifier_escalates_life_safety_and_avalanche_keywords() -> None:
    from frostline.intelligence.prioritisation import classify_text_incident

    cls_rescue, score_rescue, exp_rescue = classify_text_incident(
        "emergency_assistance",
        "Family trapped with severe hypothermia near Losar",
        "Elderly resident needs oxygen and rescue",
        "critical",
    )
    cls_snow, score_snow, _ = classify_text_incident(
        "snowfall_hazard",
        "Light overnight snowfall on side lane",
        "Flurries near market road",
        "low",
    )

    assert cls_rescue == "life_safety_rescue"
    assert score_rescue > score_snow + 45.0
    assert "life-safety keyword" in exp_rescue
    assert cls_snow == "severe_weather_hazard"


@pytest.mark.asyncio
async def test_stage7_blocked_road_detection_evacuation_routes_prioritisation_and_allocation(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    citizen_headers = make_auth_headers(seeded_users["citizen"])
    responder_headers = make_auth_headers(seeded_users["field_responder"])
    commander_headers = make_auth_headers(seeded_users["commander"])
    other_district_headers = make_auth_headers(seeded_users["citizen_other"])

    # 1. Seed verified demographics & tight inventory for Losar + multi-depot stock
    demo_resp = await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/demographics",
        headers=commander_headers,
        json={
            "total_population": 340,
            "households": 72,
            "elderly_count": 68,
            "children_under_5_count": 32,
            "persons_with_disabilities_count": 14,
            "pregnant_or_lactating_count": 8,
            "chronic_medical_dependent_count": 19,
            "provenance": "verified",
            "source": "District Emergency Census Verification 2026",
        },
    )
    assert demo_resp.status_code == 200

    # Losar has only ~1 day of food & ~1 day of medicine
    inv_resp = await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/inventory",
        headers=responder_headers,
        json={
            "items": [
                {"category": "food", "quantity": 220.0, "unit": "kg"},
                {"category": "essential_medicine", "quantity": 35.0, "unit": "patient_days"},
            ],
            "provenance": "verified",
            "source": "Field Responder Stock Audit",
        },
    )
    assert inv_resp.status_code == 200

    # Split food across TWO depots so secondary depot fallback is exercised:
    # Kaza Depot (nearest to Losar) has partial stock (600 kg); Keylong Depot covers remainder!
    for depot_code, depot_items in [
        (
            "DEPOT-KAZA",
            [
                {"category": "food", "quantity": 600.0, "unit": "kg"},
                {"category": "essential_medicine", "quantity": 500.0, "unit": "patient_days"},
            ],
        ),
        (
            "DEPOT-KEYLONG",
            [
                {"category": "food", "quantity": 4000.0, "unit": "kg"},
            ],
        ),
    ]:
        d_resp = await client.put(
            f"/api/v1/resources/depots/{depot_code}/inventory",
            headers=commander_headers,
            json={
                "items": depot_items,
                "provenance": "verified",
                "source": "District Supply Office Ledger",
            },
        )
        assert d_resp.status_code == 200

    # 2. Submit two citizen reports:
    # (a) Unverified blocked_road near Losar-Kaza highway -> suspected_blocked_unverified
    rep_block = await client.post(
        "/api/v1/community/reports",
        headers={**citizen_headers, "Idempotency-Key": f"stage7-blk-{uuid.uuid4()}"},
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "category": "blocked_road",
            "severity": "high",
            "title": "Avalanche snowdrift blocking NH-505 near Losar",
            "description": "Heavy snow wall blocking 200m stretch towards Kaza.",
            "latitude": 32.441,
            "longitude": 77.752,
        },
    )
    assert rep_block.status_code == 201

    # (b) Critical emergency assistance report + verify it by responder so it ranks at top
    rep_sos = await client.post(
        "/api/v1/community/reports",
        headers={**citizen_headers, "Idempotency-Key": f"stage7-sos-{uuid.uuid4()}"},
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "category": "emergency_assistance",
            "severity": "critical",
            "title": "Elderly patient trapped with severe hypothermia in Losar",
            "description": "Medical emergency requiring oxygen support immediately.",
            "latitude": 32.440,
            "longitude": 77.751,
        },
    )
    assert rep_sos.status_code == 201
    sos_id = rep_sos.json()["id"]

    verify_resp = await client.post(
        f"/api/v1/community/reports/{sos_id}/verify",
        headers=responder_headers,
        json={
            "verification_status": "responder_verified",
            "expected_version": 1,
            "notes": "Confirmed via Panchayat satellite phone.",
        },
    )
    assert verify_resp.status_code == 200

    # 3. RBAC: citizens and cross-district users cannot access responder/commander intel
    assert (
        await client.get("/api/v1/intelligence/districts/IN-HP-LS/summary", headers=citizen_headers)
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/intelligence/districts/IN-HP-LS/summary", headers=other_district_headers
        )
    ).status_code == 403

    # 4. Inspect full Geospatial Intelligence Summary (before closing Kunzum Pass)
    summary_resp = await client.get(
        "/api/v1/intelligence/districts/IN-HP-LS/summary",
        headers=commander_headers,
    )
    assert summary_resp.status_code == 200
    summary = summary_resp.json()
    assert summary["deterministic_offline_capable"] is True
    assert summary["requires_human_approval"] is True
    assert summary["suspected_blocked_roads"] >= 1
    assert summary["verified_population_settlements"] == 1
    assert any(z["exposure_basis"] == "unavailable" for z in summary["settlement_risk_zones"])

    # Suspected blockage must NEVER auto-mutate official road status
    suspected_segs = [
        b
        for b in summary["blocked_roads"]
        if b["detection_state"] == "suspected_blocked_unverified"
    ]
    assert len(suspected_segs) >= 1
    assert all(b["requires_field_verification"] is True for b in suspected_segs)
    assert all(b["official_status"] != "closed" for b in suspected_segs)

    # Verified life-safety emergency ranks #1 above unverified road blockage
    prio_items = summary["prioritised_incidents"]["items"]
    assert len(prio_items) >= 2
    assert prio_items[0]["source_id"] == sos_id
    assert prio_items[0]["unified_hazard_class"] == "life_safety_rescue"
    assert prio_items[0]["priority_tier"] in {"P0", "P1"}
    assert len(prio_items[0]["factors"]) == 5

    # Resource allocation uses Kaza depot first and falls back to Keylong for remainder
    food_allocs = [
        a
        for a in summary["resource_allocations"]["items"]
        if a["settlement_code"] == "LS-LOSAR" and a["category"] == "food"
    ]
    assert len(food_allocs) == 2
    assert {a["source_depot_code"] for a in food_allocs} == {"DEPOT-KAZA", "DEPOT-KEYLONG"}
    assert all(a["requires_human_approval"] is True for a in food_allocs)
    assert all(a["active_incident_severity_boost"] > 0 for a in food_allocs)

    # 5. Evacuation routes: normal vs. avoid_suspected_blockages=true
    evac_default = await client.get(
        "/api/v1/intelligence/districts/IN-HP-LS/routes/evacuation",
        params={"origin_settlement_code": "LS-LOSAR", "avoid_suspected_blockages": "false"},
        headers=commander_headers,
    )
    assert evac_default.status_code == 200
    evac_d = evac_default.json()
    assert evac_d["primary_route"] is not None
    assert evac_d["requires_human_approval"] is True

    # Officially close Kunzum Pass -> verify confirmed blockage & evacuation update
    close_kunzum = await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        headers=responder_headers,
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "BRO Winter Bulletin",
        },
    )
    assert close_kunzum.status_code == 200

    evac_avoid = await client.get(
        "/api/v1/intelligence/districts/IN-HP-LS/routes/evacuation",
        params={"origin_settlement_code": "LS-LOSAR", "avoid_suspected_blockages": "true"},
        headers=commander_headers,
    )
    assert evac_avoid.status_code == 200
    evac_a = evac_avoid.json()
    # With Kunzum closed AND Losar-Kaza suspected blocked avoided, Losar has no safe ground route!
    assert evac_a["evacuation_feasibility"] == "airlift_or_clearance_required"
    assert evac_a["primary_route"] is None

    # 6. Human approval draft: responder forbidden (403), commander creates OPEN audited action
    draft_payload = {
        "settlement_code": "LS-LOSAR",
        "recommendation_type": "resource_staging",
        "title": "Stage food & medicine convoy for Losar pending BRO clearance",
        "rationale": "Losar has P0/P1 hypothermia emergency and <2d verified food stock.",
        "priority": "P0",
        "source_reference": f"incident:{sos_id}",
        "estimated_quantity_note": "600 kg food + 35 patient-days medicine from DEPOT-KAZA",
    }
    assert (
        await client.post(
            "/api/v1/intelligence/districts/IN-HP-LS/recommendations/approve-draft",
            headers=responder_headers,
            json=draft_payload,
        )
    ).status_code == 403

    draft_ok = await client.post(
        "/api/v1/intelligence/districts/IN-HP-LS/recommendations/approve-draft",
        headers=commander_headers,
        json=draft_payload,
    )
    assert draft_ok.status_code == 201
    draft_body = draft_ok.json()
    assert draft_body["status"] == "open"
    assert draft_body["requires_dispatch_approval"] is True
    assert draft_body["audit_recorded"] is True

    # Audit ledger chain remains cryptographically valid
    audit_verify = await client.get("/api/v1/audit/verify", headers=commander_headers)
    assert audit_verify.status_code == 200
    assert audit_verify.json()["valid"] is True
