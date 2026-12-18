"""TDD tests for Citizen Community Network: reports, idempotency, dedupe, validation & RBAC."""

from __future__ import annotations

import uuid

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_citizen_report_submission_defaults_unverified_and_supports_idempotent_replay(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    cit_headers = make_auth_headers(seeded_users["citizen"])
    idem_key = str(uuid.uuid4())

    payload = {
        "district_code": "IN-HP-LS",
        "settlement_code": "LS-LOSAR",
        "category": "blocked_road",
        "severity": "high",
        "title": "Snowdrift blocking NH-505 west of Losar",
        "description": "Heavy overnight drift (~1.2m) blocking single-lane passage near bridge.",
        "latitude": 32.4375,
        "longitude": 77.7506,
    }

    r1 = await client.post(
        "/api/v1/community/reports",
        json=payload,
        headers={**cit_headers, "Idempotency-Key": idem_key},
    )
    assert r1.status_code == 201
    rep1 = r1.json()
    # Unverified citizen report must NEVER be treated as a confirmed incident
    assert rep1["verification_status"] == "unverified"
    assert rep1["provenance"] == "estimated"
    assert rep1["idempotent_replay"] is False
    assert rep1["idempotency_key"] == idem_key

    # Replaying identical Idempotency-Key (offline retry) returns existing report safely
    r2 = await client.post(
        "/api/v1/community/reports",
        json=payload,
        headers={**cit_headers, "Idempotency-Key": idem_key},
    )
    assert r2.status_code == 200
    rep2 = r2.json()
    assert rep2["id"] == rep1["id"]
    assert rep2["idempotent_replay"] is True

    # Second distinct citizen submitting near-duplicate within 2 km gets duplicate flag
    other_headers = make_auth_headers(seeded_users["citizen_other"])
    r3 = await client.post(
        "/api/v1/community/reports",
        json={**payload, "latitude": 32.4380, "longitude": 77.7510},
        headers={**other_headers, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert r3.status_code == 201
    assert r3.json()["possible_duplicate_of_id"] == rep1["id"]


@pytest.mark.asyncio
async def test_community_corroboration_and_responder_verification_with_concurrency_and_audit(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    cit1 = make_auth_headers(seeded_users["citizen"])
    cit2 = make_auth_headers(seeded_users["citizen_other"])
    resp_headers = make_auth_headers(seeded_users["field_responder"])

    created = await client.post(
        "/api/v1/community/reports",
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-KIBBER",
            "category": "fuel_shortage",
            "severity": "critical",
            "title": "Heating kerosene & LPG cylinders nearly exhausted in Kibber",
            "description": "14 households report less than 2 days of heating fuel remaining.",
            "latitude": 32.3317,
            "longitude": 78.0089,
        },
        headers={**cit1, "Idempotency-Key": str(uuid.uuid4())},
    )
    assert created.status_code == 201
    report_id = created.json()["id"]

    # Second citizen confirms report -> increments confirm_count
    v1 = await client.post(
        f"/api/v1/community/reports/{report_id}/validate",
        json={"vote": "confirm", "note": "Confirmed with Panchayat storekeeper."},
        headers=cit2,
    )
    assert v1.status_code == 200
    assert v1.json()["confirm_count"] == 1

    # Citizen cannot officially mark report as responder_verified
    denied = await client.post(
        f"/api/v1/community/reports/{report_id}/verify",
        json={
            "verification_status": "responder_verified",
            "expected_version": 1,
            "notes": "Self-verifying",
        },
        headers=cit1,
    )
    assert denied.status_code == 403

    # Field responder officially verifies report -> promotes provenance to 'verified'
    verified = await client.post(
        f"/api/v1/community/reports/{report_id}/verify",
        json={
            "verification_status": "responder_verified",
            "expected_version": 1,
            "notes": "Verified on-site by Block Relief Officer.",
        },
        headers=resp_headers,
    )
    assert verified.status_code == 200
    vbody = verified.json()
    assert vbody["verification_status"] == "responder_verified"
    assert vbody["provenance"] == "verified"
    assert vbody["version"] == 2

    # Stale expected_version=1 MUST trigger 409 conflict
    conflict = await client.post(
        f"/api/v1/community/reports/{report_id}/verify",
        json={
            "verification_status": "rejected",
            "expected_version": 1,
            "notes": "Stale override attempt",
        },
        headers=resp_headers,
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "concurrent_update_conflict"

    # Citizen location-specific warnings endpoint returns structured warnings
    warn = await client.get(
        "/api/v1/community/districts/IN-HP-LS/warnings",
        headers=cit1,
    )
    assert warn.status_code == 200
    assert warn.json()["district_code"] == "IN-HP-LS"
    assert "items" in warn.json()

    # Audit chain intact
    audit = await client.get(
        "/api/v1/audit/verify", headers=make_auth_headers(seeded_users["admin"])
    )
    assert audit.json()["valid"] is True
