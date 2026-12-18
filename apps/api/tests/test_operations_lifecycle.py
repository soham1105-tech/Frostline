"""TDD tests for Operational Alerts deduplication, 5-stage Action Lifecycle, RBAC & concurrency."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_alert_generation_explains_shortages_and_prevents_duplicates(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    cmd_headers = make_auth_headers(seeded_users["commander"])

    # Create critical food shortage in Kibber (200 people -> 130 kg/day, stock 200 kg -> 1.54 days)
    await client.put(
        "/api/v1/resources/settlements/LS-KIBBER/demographics",
        json={
            "total_population": 200,
            "households": 40,
            "elderly_count": 30,
            "children_under_5_count": 15,
            "persons_with_disabilities_count": 5,
            "pregnant_or_lactating_count": 3,
            "chronic_medical_dependent_count": 7,
            "provenance": "verified",
            "source": "Kibber Roll",
        },
        headers=cmd_headers,
    )
    await client.put(
        "/api/v1/resources/settlements/LS-KIBBER/inventory",
        json={
            "items": [{"category": "food", "quantity": 200.0, "unit": "kg"}],
            "provenance": "verified",
            "source": "Kibber Audit",
        },
        headers=cmd_headers,
    )

    # First evaluation creates active alert
    eval1 = await client.post(
        "/api/v1/ops/districts/IN-HP-LS/alerts/evaluate", headers=cmd_headers
    )
    assert eval1.status_code == 200
    body1 = eval1.json()
    assert body1["created_count"] >= 1
    assert any(
        a["settlement_code"] == "LS-KIBBER" and a["alert_type"] == "resource_shortage"
        for a in body1["active_alerts"]
    )

    # Second evaluation MUST NOT create duplicate active alerts!
    eval2 = await client.post(
        "/api/v1/ops/districts/IN-HP-LS/alerts/evaluate", headers=cmd_headers
    )
    assert eval2.status_code == 200
    body2 = eval2.json()
    assert body2["created_count"] == 0
    assert body2["updated_count"] >= 1
    assert len(body2["active_alerts"]) == len(body1["active_alerts"])


@pytest.mark.asyncio
async def test_action_lifecycle_transitions_human_approval_rbac_and_concurrency_conflict(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    resp_headers = make_auth_headers(seeded_users["field_responder"])
    cmd_headers = make_auth_headers(seeded_users["commander"])
    cit_headers = make_auth_headers(seeded_users["citizen"])

    # Citizen cannot create operational command action
    denied_create = await client.post(
        "/api/v1/ops/actions",
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "action_type": "supply_dispatch",
            "title": "Pre-position winter rations to Losar",
            "description": "Stage 1500 kg food from Kaza hub before forecast storm.",
        },
        headers=cit_headers,
    )
    assert denied_create.status_code == 403

    # Field responder creates action in 'open' status (version 1)
    create_resp = await client.post(
        "/api/v1/ops/actions",
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "action_type": "supply_dispatch",
            "title": "Pre-position winter rations to Losar",
            "description": "Stage 1500 kg food from Kaza hub before forecast storm.",
            "assigned_to_user_id": str(seeded_users["field_responder"].id),
        },
        headers=resp_headers,
    )
    assert create_resp.status_code == 201
    action = create_resp.json()
    action_id = action["id"]
    assert action["status"] == "open"
    assert action["version"] == 1

    # Invalid jump open -> dispatched MUST be rejected (409)
    bad_jump = await client.post(
        f"/api/v1/ops/actions/{action_id}/transition",
        json={
            "to_status": "dispatched",
            "expected_version": 1,
            "human_approval_confirmed": True,
            "notes": "Trying to skip acknowledge",
        },
        headers=cmd_headers,
    )
    assert bad_jump.status_code == 409
    assert bad_jump.json()["error"]["code"] == "invalid_status_transition"

    # Step 1: open -> acknowledged (version 1 -> 2)
    ack_resp = await client.post(
        f"/api/v1/ops/actions/{action_id}/transition",
        json={
            "to_status": "acknowledged",
            "expected_version": 1,
            "notes": "Kaza depot confirmed vehicle availability.",
        },
        headers=resp_headers,
    )
    assert ack_resp.status_code == 200
    assert ack_resp.json()["status"] == "acknowledged"
    assert ack_resp.json()["version"] == 2

    # Concurrency conflict: stale expected_version=1 MUST return 409 conflict
    stale = await client.post(
        f"/api/v1/ops/actions/{action_id}/transition",
        json={
            "to_status": "dispatched",
            "expected_version": 1,
            "human_approval_confirmed": True,
            "notes": "Stale concurrent request",
        },
        headers=cmd_headers,
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "concurrent_update_conflict"

    # Step 2: acknowledged -> dispatched requires commander/admin AND explicit human approval
    resp_dispatch_denied = await client.post(
        f"/api/v1/ops/actions/{action_id}/transition",
        json={
            "to_status": "dispatched",
            "expected_version": 2,
            "human_approval_confirmed": True,
            "notes": "Responder trying to self-approve dispatch",
        },
        headers=resp_headers,
    )
    assert resp_dispatch_denied.status_code == 403

    cmd_missing_approval = await client.post(
        f"/api/v1/ops/actions/{action_id}/transition",
        json={
            "to_status": "dispatched",
            "expected_version": 2,
            "human_approval_confirmed": False,
            "notes": "Missing human approval flag",
        },
        headers=cmd_headers,
    )
    assert cmd_missing_approval.status_code == 400
    assert cmd_missing_approval.json()["error"]["code"] == "human_approval_required"

    dispatch_resp = await client.post(
        f"/api/v1/ops/actions/{action_id}/transition",
        json={
            "to_status": "dispatched",
            "expected_version": 2,
            "human_approval_confirmed": True,
            "notes": "Commander approved convoy HP-42-1042 from Kaza.",
            "evidence": {"convoy_id": "HP-42-1042", "manifest_kg": 1500},
        },
        headers=cmd_headers,
    )
    assert dispatch_resp.status_code == 200
    assert dispatch_resp.json()["status"] == "dispatched"
    assert dispatch_resp.json()["version"] == 3
    assert dispatch_resp.json()["dispatch_approved_by_user_id"] == str(seeded_users["commander"].id)

    # Step 3: dispatched -> verified by field responder with delivery evidence
    verify_resp = await client.post(
        f"/api/v1/ops/actions/{action_id}/transition",
        json={
            "to_status": "verified",
            "expected_version": 3,
            "notes": "Received and signed by Losar Panchayat storekeeper.",
            "evidence": {"receipt_no": "LS-2026-884", "delivered_kg": 1500},
        },
        headers=resp_headers,
    )
    assert verify_resp.status_code == 200
    assert verify_resp.json()["status"] == "verified"
    assert verify_resp.json()["version"] == 4

    # Step 4: verified -> closed requires commander/admin + human approval
    close_resp = await client.post(
        f"/api/v1/ops/actions/{action_id}/transition",
        json={
            "to_status": "closed",
            "expected_version": 4,
            "human_approval_confirmed": True,
            "notes": "Delivery reconciled and action closed.",
        },
        headers=cmd_headers,
    )
    assert close_resp.status_code == 200
    closed = close_resp.json()
    assert closed["status"] == "closed"
    assert closed["version"] == 5
    assert closed["closed_at"] is not None
    assert len(closed["history"]) == 5  # creation + 4 transitions

    # Audit chain remains intact and covers all action lifecycle events
    audit_verify = await client.get(
        "/api/v1/audit/verify", headers=make_auth_headers(seeded_users["admin"])
    )
    assert audit_verify.status_code == 200
    assert audit_verify.json()["valid"] is True
    assert audit_verify.json()["records"] >= 5
