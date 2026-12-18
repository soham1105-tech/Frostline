"""TDD tests for SHA-256 hash-chained audit ledger and tamper detection."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.db.models import User


@pytest.mark.asyncio
async def test_audit_ledger_records_auth_events_and_verifies_hash_chain(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    # Trigger multiple audited events
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "citizen@frostline.example", "password": "StrongPass!123"},
    )
    assert login_resp.status_code == 200

    role_resp = await client.patch(
        f"/api/v1/admin/users/{seeded_users['citizen'].id}/role",
        json={"role": "field_responder", "district_code": "IN-HP-LS"},
        headers=make_auth_headers(seeded_users["admin"]),
    )
    assert role_resp.status_code == 200

    # Citizen & field_responder cannot read audit ledger
    for denied in ("citizen_other", "field_responder"):
        r = await client.get(
            "/api/v1/audit/entries",
            headers=make_auth_headers(seeded_users[denied]),
        )
        assert r.status_code == 403

    # Commander & admin can inspect and verify ledger
    entries_resp = await client.get(
        "/api/v1/audit/entries",
        headers=make_auth_headers(seeded_users["commander"]),
    )
    assert entries_resp.status_code == 200
    items = entries_resp.json()["items"]
    assert len(items) >= 2
    assert items[0]["previous_hash"] is None
    assert items[1]["previous_hash"] == items[0]["record_hash"]

    verify_resp = await client.get(
        "/api/v1/audit/verify",
        headers=make_auth_headers(seeded_users["admin"]),
    )
    assert verify_resp.status_code == 200
    verify_body = verify_resp.json()
    assert verify_body["valid"] is True
    assert verify_body["records"] == len(items)
    assert verify_body["final_hash"] == items[-1]["record_hash"]


@pytest.mark.asyncio
async def test_audit_ledger_detects_tampering(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    await client.post(
        "/api/v1/auth/login",
        json={"email": "citizen@frostline.example", "password": "StrongPass!123"},
    )
    await client.post(
        "/api/v1/auth/login",
        json={"email": "commander@frostline.example", "password": "StrongPass!123"},
    )

    # Simulate direct database tampering on first audit row
    await db_session.execute(
        text(
            "UPDATE audit_ledger SET action = 'tampered.action' "
            "WHERE sequence_no = (SELECT MIN(sequence_no) FROM audit_ledger)"
        )
    )
    await db_session.commit()

    verify_resp = await client.get(
        "/api/v1/audit/verify",
        headers=make_auth_headers(seeded_users["admin"]),
    )
    assert verify_resp.status_code == 200
    body = verify_resp.json()
    assert body["valid"] is False
    assert body["reason"] == "record hash mismatch"
    assert body["failed_sequence_no"] == 1
