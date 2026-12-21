"""Tests for Amazon Cognito email-OTP auth while keeping local demo accounts untouched."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.db.models import User, UserRole


@pytest.mark.asyncio
async def test_auth_config_reports_cognito_state(
    client: AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("COGNITO_USER_POOL_ID", raising=False)
    monkeypatch.delenv("COGNITO_CLIENT_ID", raising=False)
    r_off = await client.get("/api/v1/auth/config")
    assert r_off.status_code == 200
    assert r_off.json() == {"cognito_enabled": False, "email_verification_required": False}

    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_TestPool123")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "testclientid123456")
    from frostline.core.config import get_settings

    get_settings.cache_clear()
    try:
        r_on = await client.get("/api/v1/auth/config")
        assert r_on.status_code == 200
        assert r_on.json() == {"cognito_enabled": True, "email_verification_required": True}
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_cognito_signup_otp_confirm_login_blocks_admin_and_preserves_demo(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frostline.auth import router as auth_router
    from frostline.core.config import get_settings
    from frostline.core.security import hash_password

    monkeypatch.setenv("COGNITO_USER_POOL_ID", "ap-south-1_TestPool123")
    monkeypatch.setenv("COGNITO_CLIENT_ID", "testclientid123456")
    get_settings.cache_clear()

    # Seed a demo @frostline.in user untouched
    demo_user = User(
        email="commander@frostline.in",
        full_name="Meera Thakur",
        password_hash=hash_password("FrostlineDev#2026!"),
        role=UserRole.COMMANDER.value,
        district_code="IN-HP-LS",
        is_active=True,
    )
    db_session.add(demo_user)
    await db_session.commit()

    called: dict[str, object] = {}

    async def _fake_sign_up(*, email: str, password: str, full_name: str):
        called["signup"] = (email, full_name)
        return {"UserSub": "sub-123", "UserConfirmed": False}

    async def _fake_confirm(*, email: str, code: str):
        called["confirm"] = (email, code)

    async def _fake_resend(*, email: str):
        called["resend"] = email

    async def _fake_login(*, email: str, password: str):
        called["login"] = email
        return {
            "sub": "sub-123",
            "email": email,
            "email_verified": True,
            "name": "Verified Resident",
        }

    monkeypatch.setattr(auth_router, "cognito_sign_up", _fake_sign_up)
    monkeypatch.setattr(auth_router, "cognito_confirm_sign_up", _fake_confirm)
    monkeypatch.setattr(auth_router, "cognito_resend_code", _fake_resend)
    monkeypatch.setattr(auth_router, "cognito_login", _fake_login)

    try:
        # 1. Direct /auth/register is blocked when Cognito email OTP is active
        bypass = await client.post(
            "/api/v1/auth/register",
            json={
                "email": "bypass@example.com",
                "full_name": "Bypass Attempt",
                "password": "StrongPassword!2026",
            },
        )
        assert bypass.status_code == 403

        # 2. Cognito signup blocks admin self-elevation (defaults to citizen) & stays inactive
        reg = await client.post(
            "/api/v1/auth/cognito/register",
            json={
                "email": "real.user@example.com",
                "full_name": "Real User",
                "password": "StrongPassword!2026",
                "district_code": "IN-HP-LS",
                "role": "admin",
            },
        )
        assert reg.status_code == 201
        assert reg.json()["email_verification_required"] is True

        pending = (
            await db_session.execute(select(User).where(User.email == "real.user@example.com"))
        ).scalar_one()
        assert pending.is_active is False
        assert pending.role == UserRole.CITIZEN.value

        # 3. Resend code works
        resend = await client.post(
            "/api/v1/auth/cognito/resend",
            json={"email": "real.user@example.com"},
        )
        assert resend.status_code == 200
        assert called["resend"] == "real.user@example.com"

        # 4. Confirm 6-digit email OTP activates user
        conf = await client.post(
            "/api/v1/auth/cognito/confirm",
            json={"email": "real.user@example.com", "code": "654321"},
        )
        assert conf.status_code == 200
        assert conf.json()["verified"] is True
        await db_session.refresh(pending)
        assert pending.is_active is True

        # 5. Login via Cognito succeeds and returns FROSTLINE RBAC tokens
        log = await client.post(
            "/api/v1/auth/cognito/login",
            json={"email": "real.user@example.com", "password": "StrongPassword!2026"},
        )
        assert log.status_code == 200
        assert log.json()["user"]["email"] == "real.user@example.com"

        # 6. Pre-seeded @frostline.in demo account STILL logs in untouched via /auth/cognito/login
        demo_log = await client.post(
            "/api/v1/auth/cognito/login",
            json={"email": "commander@frostline.in", "password": "FrostlineDev#2026!"},
        )
        assert demo_log.status_code == 200
        assert demo_log.json()["user"]["role"] == "commander"
    finally:
        get_settings.cache_clear()
