"""Authentication & refresh-token rotation business logic."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.schemas import AuthTokenResponse, UserResponse
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.core.security import (
    create_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from frostline.db.models import District, RefreshToken, User, UserRole


def to_user_response(user: User) -> UserResponse:
    return UserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        role=user.role_enum,
        district_code=user.district_code,
        is_active=user.is_active,
        created_at=user.created_at,
    )


async def _issue_token_pair(
    session: AsyncSession,
    *,
    user: User,
    family_id: uuid.UUID | None = None,
) -> tuple[AuthTokenResponse, RefreshToken]:
    settings = get_settings()
    now = datetime.now(UTC)
    raw_refresh = generate_refresh_token()
    refresh_row = RefreshToken(
        id=uuid.uuid4(),
        user_id=user.id,
        family_id=family_id or uuid.uuid4(),
        token_hash=hash_refresh_token(raw_refresh),
        expires_at=now + timedelta(days=settings.jwt_refresh_token_expire_days),
        created_at=now,
    )
    session.add(refresh_row)
    await session.flush()

    access_token = create_access_token(
        subject=str(user.id),
        role=user.role_enum.value,
        district_code=user.district_code,
    )
    response = AuthTokenResponse(
        access_token=access_token,
        refresh_token=raw_refresh,
        expires_in_seconds=settings.jwt_access_token_expire_minutes * 60,
        user=to_user_response(user),
    )
    return response, refresh_row


_SELF_SIGNUP_ROLES: dict[str, UserRole] = {
    "citizen": UserRole.CITIZEN,
    "field_responder": UserRole.FIELD_RESPONDER,
    "responder": UserRole.FIELD_RESPONDER,
    "commander": UserRole.COMMANDER,
}


async def register_user(
    session: AsyncSession,
    *,
    email: str,
    full_name: str,
    password: str,
    district_code: str | None,
    requested_role: str | None = None,
) -> AuthTokenResponse:
    normalized_email = email.strip().lower()
    existing = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(
            code="email_already_registered",
            message="An account with this email address already exists.",
            status_code=status.HTTP_409_CONFLICT,
        )

    resolved_district = district_code or get_settings().default_district_code
    district = await session.get(District, resolved_district)
    if district is None:
        raise AppError(
            code="invalid_district",
            message=f"Unknown operational district '{resolved_district}'.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    # Admin self-elevation is strictly forbidden; unknown values default to citizen.
    norm_role = (requested_role or "citizen").strip().lower()
    assigned_role = _SELF_SIGNUP_ROLES.get(norm_role, UserRole.CITIZEN)

    user = User(
        email=normalized_email,
        full_name=full_name.strip(),
        password_hash=hash_password(password),
        role=assigned_role.value,
        district_code=district.code,
        is_active=True,
    )
    session.add(user)
    await session.flush()

    tokens, _ = await _issue_token_pair(session, user=user)
    await append_audit_record(
        session,
        actor_user_id=user.id,
        actor_role=user.role_enum.value,
        action="auth.register",
        resource_type="user",
        resource_id=str(user.id),
        district_code=user.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={
            "email": user.email,
            "requested_role": norm_role,
            "assigned_role": assigned_role.value,
        },
    )
    await session.commit()
    await session.refresh(user)
    tokens.user = to_user_response(user)
    return tokens


async def login_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
) -> AuthTokenResponse:
    normalized_email = email.strip().lower()
    user = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if user is None or not user.is_active or not verify_password(password, user.password_hash):
        raise AppError(
            code="invalid_credentials",
            message="Invalid email or password.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    tokens, _ = await _issue_token_pair(session, user=user)
    await append_audit_record(
        session,
        actor_user_id=user.id,
        actor_role=user.role_enum.value,
        action="auth.login",
        resource_type="user",
        resource_id=str(user.id),
        district_code=user.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={"email": user.email},
    )
    await session.commit()
    return tokens


async def rotate_refresh_token(
    session: AsyncSession,
    *,
    raw_refresh_token: str,
) -> AuthTokenResponse:
    token_hash = hash_refresh_token(raw_refresh_token)
    token_row = (
        await session.execute(select(RefreshToken).where(RefreshToken.token_hash == token_hash))
    ).scalar_one_or_none()
    if token_row is None:
        raise AppError(
            code="invalid_refresh_token",
            message="Refresh token is invalid.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    now = datetime.now(UTC)

    # Reuse detection: an already-revoked token was replayed -> revoke entire family.
    if token_row.revoked_at is not None:
        await session.execute(
            update(RefreshToken)
            .where(RefreshToken.family_id == token_row.family_id)
            .where(RefreshToken.revoked_at.is_(None))
            .values(revoked_at=now)
        )
        await append_audit_record(
            session,
            actor_user_id=token_row.user_id,
            actor_role="system",
            action="auth.refresh_token_reused",
            resource_type="refresh_token_family",
            resource_id=str(token_row.family_id),
            provenance=DataProvenance.VERIFIED,
            payload={"compromised_token_id": str(token_row.id)},
        )
        await session.commit()
        raise AppError(
            code="refresh_token_reused",
            message="Refresh token reuse detected. Session family has been revoked.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    if token_row.expires_at <= now:
        token_row.revoked_at = now
        await session.commit()
        raise AppError(
            code="refresh_token_expired",
            message="Refresh token has expired.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    user = await session.get(User, token_row.user_id)
    if user is None or not user.is_active:
        raise AppError(
            code="inactive_or_unknown_user",
            message="Account is inactive.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    tokens, replacement = await _issue_token_pair(
        session, user=user, family_id=token_row.family_id
    )
    token_row.revoked_at = now
    token_row.replaced_by_id = replacement.id

    await append_audit_record(
        session,
        actor_user_id=user.id,
        actor_role=user.role_enum.value,
        action="auth.refresh_rotated",
        resource_type="refresh_token",
        resource_id=str(replacement.id),
        district_code=user.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={"family_id": str(token_row.family_id), "previous_token_id": str(token_row.id)},
    )
    await session.commit()
    return tokens


async def logout_user(
    session: AsyncSession,
    *,
    current_user: User,
    raw_refresh_token: str,
) -> None:
    token_hash = hash_refresh_token(raw_refresh_token)
    token_row = (
        await session.execute(
            select(RefreshToken)
            .where(RefreshToken.token_hash == token_hash)
            .where(RefreshToken.user_id == current_user.id)
        )
    ).scalar_one_or_none()
    if token_row is not None and token_row.revoked_at is None:
        token_row.revoked_at = datetime.now(UTC)
    await append_audit_record(
        session,
        actor_user_id=current_user.id,
        actor_role=current_user.role_enum.value,
        action="auth.logout",
        resource_type="user",
        resource_id=str(current_user.id),
        district_code=current_user.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={"token_revoked": token_row is not None},
    )
    await session.commit()
