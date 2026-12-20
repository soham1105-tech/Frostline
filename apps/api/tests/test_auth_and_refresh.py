"""TDD tests for Argon2id auth, JWT access tokens, and rotating refresh tokens."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.db.models import RefreshToken, User, UserRole


@pytest.mark.asyncio
async def test_register_creates_citizen_with_argon2_hash_and_blocks_role_escalation(
    client: AsyncClient, db_session: AsyncSession
) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "keylong.resident@frostline.example",
            "full_name": "Dorje Wangchuk",
            "password": "WinterSafePassword!2026",
            "district_code": "IN-HP-LS",
            "role": "admin",  # Attempted privilege escalation must be ignored/rejected
        },
    )
    assert response.status_code == 201
    data = response.json()
    assert data["user"]["email"] == "keylong.resident@frostline.example"
    assert data["user"]["role"] == "citizen"
    assert data["user"]["district_code"] == "IN-HP-LS"
    assert "access_token" in data
    assert "refresh_token" in data

    user = (
        await db_session.execute(
            select(User).where(User.email == "keylong.resident@frostline.example")
        )
    ).scalar_one()
    assert user.role == UserRole.CITIZEN
    assert user.password_hash.startswith("$argon2id$")
    assert "WinterSafePassword!2026" not in user.password_hash


@pytest.mark.asyncio
async def test_register_allows_citizen_responder_and_commander_selection(
    client: AsyncClient,
) -> None:
    for requested_role, expected_role in [
        ("citizen", "citizen"),
        ("field_responder", "field_responder"),
        ("commander", "commander"),
    ]:
        resp = await client.post(
            "/api/v1/auth/register",
            json={
                "email": f"new.{requested_role}@frostline.example",
                "full_name": f"New {requested_role}",
                "password": "WinterSafePassword!2026",
                "district_code": "IN-HP-LS",
                "role": requested_role,
            },
        )
        assert resp.status_code == 201
        assert resp.json()["user"]["role"] == expected_role
        assert resp.json()["user"]["district_code"] == "IN-HP-LS"


@pytest.mark.asyncio
async def test_officer_can_contact_area_citizens_with_privacy_isolation(
    client: AsyncClient,
    seeded_users: dict[str, User],
    db_session: AsyncSession,
) -> None:
    from frostline.geospatial.models import Settlement

    # Ensure LS-LOSAR exists in test DB
    if await db_session.get(Settlement, "LS-LOSAR") is None:
        from geoalchemy2.elements import WKTElement

        db_session.add(
            Settlement(
                code="LS-LOSAR",
                district_code="IN-HP-LS",
                name="Losar",
                valley="Spiti",
                settlement_type="village",
                elevation_m=4085,
                latitude=32.4375,
                longitude=77.7525,
                geom=WKTElement("POINT(77.7525 32.4375)", srid=4326),
                provenance="verified",
                source="test",
            )
        )
        await db_session.commit()

    # Register a second citizen to verify privacy between citizens
    reg_b = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "second.citizen@frostline.example",
            "full_name": "Second Resident",
            "password": "WinterSafePassword!2026",
            "district_code": "IN-HP-LS",
            "role": "citizen",
        },
    )
    assert reg_b.status_code == 201
    tok_b = reg_b.json()["access_token"]

    async def _login(email: str, password: str) -> str:
        r = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
        assert r.status_code == 200
        return r.json()["access_token"]

    tok_cmd = await _login(seeded_users["commander"].email, "StrongPass!123")
    tok_cit_a = await _login(seeded_users["citizen"].email, "StrongPass!123")
    cit_a_id = str(seeded_users["citizen"].id)

    # Citizens cannot enumerate district citizens directory
    r_forbid = await client.get(
        "/api/v1/community/districts/IN-HP-LS/citizens",
        headers={"Authorization": f"Bearer {tok_cit_a}"},
    )
    assert r_forbid.status_code == 403

    # Commander can list citizens in their district
    r_list = await client.get(
        "/api/v1/community/districts/IN-HP-LS/citizens",
        headers={"Authorization": f"Bearer {tok_cmd}"},
    )
    assert r_list.status_code == 200
    assert any(c["id"] == cit_a_id for c in r_list.json())

    # Direct message from commander -> citizen A
    r_dm = await client.post(
        "/api/v1/community/messages",
        headers={"Authorization": f"Bearer {tok_cmd}"},
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "recipient_user_id": cit_a_id,
            "message_text": "Private check-in for citizen A.",
        },
    )
    assert r_dm.status_code == 201

    # Broadcast from commander -> whole district
    r_bc = await client.post(
        "/api/v1/community/messages",
        headers={"Authorization": f"Bearer {tok_cmd}"},
        json={
            "district_code": "IN-HP-LS",
            "message_text": "Kunzum Pass closed tonight. Stay indoors.",
        },
    )
    assert r_bc.status_code == 201

    # Citizen A replies to officers
    r_rep = await client.post(
        "/api/v1/community/messages",
        headers={"Authorization": f"Bearer {tok_cit_a}"},
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "message_text": "We have water for 2 days.",
        },
    )
    assert r_rep.status_code == 201

    # Citizen A sees all 3 messages
    msgs_a = (
        await client.get(
            "/api/v1/community/districts/IN-HP-LS/messages",
            headers={"Authorization": f"Bearer {tok_cit_a}"},
        )
    ).json()
    assert len(msgs_a) == 3

    # Citizen B sees ONLY the officer broadcast (never citizen A's DM or message to officers!)
    msgs_b = (
        await client.get(
            "/api/v1/community/districts/IN-HP-LS/messages",
            headers={"Authorization": f"Bearer {tok_b}"},
        )
    ).json()
    assert [m["message_text"] for m in msgs_b] == ["Kunzum Pass closed tonight. Stay indoors."]

    # Commander sees all 3 messages
    msgs_cmd = (
        await client.get(
            "/api/v1/community/districts/IN-HP-LS/messages",
            headers={"Authorization": f"Bearer {tok_cmd}"},
        )
    ).json()
    assert len(msgs_cmd) == 3


@pytest.mark.asyncio
async def test_duplicate_email_returns_consistent_error_envelope(
    client: AsyncClient, seeded_users: dict[str, User]
) -> None:
    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": seeded_users["citizen"].email,
            "full_name": "Duplicate User",
            "password": "WinterSafePassword!2026",
            "district_code": "IN-HP-LS",
        },
    )
    assert response.status_code == 409
    body = response.json()
    assert body["error"]["code"] == "email_already_registered"
    assert "message" in body["error"]


@pytest.mark.asyncio
async def test_login_refresh_rotation_and_replay_detection(
    client: AsyncClient, db_session: AsyncSession, seeded_users: dict[str, User]
) -> None:
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "citizen@frostline.example", "password": "StrongPass!123"},
    )
    assert login_resp.status_code == 200
    tokens_1 = login_resp.json()
    assert tokens_1["token_type"] == "bearer"  # noqa: S105
    assert tokens_1["access_token"]
    assert tokens_1["refresh_token"]

    # Access protected /me endpoint
    me_resp = await client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens_1['access_token']}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["email"] == "citizen@frostline.example"

    # Rotate refresh token
    refresh_resp = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens_1["refresh_token"]},
    )
    assert refresh_resp.status_code == 200
    tokens_2 = refresh_resp.json()
    assert tokens_2["refresh_token"] != tokens_1["refresh_token"]

    # Replay of already-rotated refresh token MUST fail AND revoke the token family
    replay_resp = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens_1["refresh_token"]},
    )
    assert replay_resp.status_code == 401
    assert replay_resp.json()["error"]["code"] == "refresh_token_reused"

    # The successor token from the compromised family MUST now also be revoked
    compromised_resp = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens_2["refresh_token"]},
    )
    assert compromised_resp.status_code == 401

    # Confirm all tokens in DB for this user are revoked
    rows = (
        await db_session.execute(
            select(RefreshToken).where(RefreshToken.user_id == seeded_users["citizen"].id)
        )
    ).scalars().all()
    assert len(rows) == 2
    assert all(row.revoked_at is not None for row in rows)


@pytest.mark.asyncio
async def test_logout_revokes_refresh_token(
    client: AsyncClient, seeded_users: dict[str, User]
) -> None:
    login_resp = await client.post(
        "/api/v1/auth/login",
        json={"email": "citizen@frostline.example", "password": "StrongPass!123"},
    )
    tokens = login_resp.json()

    logout_resp = await client.post(
        "/api/v1/auth/logout",
        json={"refresh_token": tokens["refresh_token"]},
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )
    assert logout_resp.status_code == 204

    refresh_after_logout = await client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens["refresh_token"]},
    )
    assert refresh_after_logout.status_code == 401
