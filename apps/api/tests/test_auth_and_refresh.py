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
