"""Authentication, RBAC admin, user IDOR-protected, and district-scope routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.cognito import (
    cognito_confirm_sign_up,
    cognito_login,
    cognito_resend_code,
    cognito_sign_up,
    generate_unusable_password_sentinel,
)
from frostline.auth.dependencies import assert_district_scope, get_current_user, require_roles
from frostline.auth.schemas import (
    AuthConfigResponse,
    AuthTokenResponse,
    CognitoConfirmRequest,
    CognitoConfirmResponse,
    CognitoRegisterResponse,
    CognitoResendRequest,
    DistrictScopeCheckResponse,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    UpdateUserRoleRequest,
    UserResponse,
    UsersListResponse,
)
from frostline.auth.service import (
    _SELF_SIGNUP_ROLES,
    _issue_token_pair,
    login_user,
    logout_user,
    register_user,
    rotate_refresh_token,
    to_user_response,
)
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.core.rate_limit import enforce_rate_limit
from frostline.core.security import hash_password, verify_password
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session

router = APIRouter(tags=["auth"])


@router.get("/auth/config", response_model=AuthConfigResponse)
async def get_auth_config() -> AuthConfigResponse:
    """Expose whether Amazon Cognito email verification is enabled on this deployment."""
    enabled = get_settings().cognito_enabled
    return AuthConfigResponse(cognito_enabled=enabled, email_verification_required=enabled)


@router.post(
    "/auth/cognito/register",
    response_model=CognitoRegisterResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register_with_cognito(
    request: Request,
    body: RegisterRequest,
    session: AsyncSession = Depends(get_db_session),
) -> CognitoRegisterResponse:
    settings = get_settings()
    enforce_rate_limit(
        request,
        scope="auth_cognito_register",
        limit=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    normalized_email = body.email.strip().lower()
    existing = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if existing is not None:
        raise AppError(
            code="email_already_registered",
            message="An account with this email already exists. Try signing in.",
            status_code=status.HTTP_409_CONFLICT,
        )

    resolved_district = body.district_code or settings.default_district_code
    district = await session.get(District, resolved_district)
    if district is None:
        raise AppError(
            code="invalid_district",
            message=f"Unknown operational district '{resolved_district}'.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    # Admin self-elevation is strictly forbidden; unknown values default to citizen.
    norm_role = (body.role or "citizen").strip().lower()
    assigned_role = _SELF_SIGNUP_ROLES.get(norm_role, UserRole.CITIZEN)

    # Trigger AWS Cognito email OTP first so DB stays clean if Cognito rejects weak password.
    await cognito_sign_up(
        email=normalized_email,
        password=body.password,
        full_name=body.full_name.strip(),
    )

    user = User(
        email=normalized_email,
        full_name=body.full_name.strip(),
        password_hash=hash_password(generate_unusable_password_sentinel()),
        role=assigned_role.value,
        district_code=district.code,
        is_active=False,  # Activated only after real email OTP verification
    )
    session.add(user)
    await session.flush()
    await append_audit_record(
        session,
        actor_user_id=user.id,
        actor_role=user.role_enum.value,
        action="auth.cognito_register_pending",
        resource_type="user",
        resource_id=str(user.id),
        district_code=user.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={"email": user.email, "assigned_role": assigned_role.value},
    )
    await session.commit()
    return CognitoRegisterResponse(
        email=normalized_email,
        email_verification_required=True,
        message="We sent a 6-digit verification code to your email.",
    )


@router.post("/auth/cognito/confirm", response_model=CognitoConfirmResponse)
async def confirm_cognito_email(
    request: Request,
    body: CognitoConfirmRequest,
    session: AsyncSession = Depends(get_db_session),
) -> CognitoConfirmResponse:
    settings = get_settings()
    enforce_rate_limit(
        request,
        scope="auth_cognito_confirm",
        limit=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    normalized_email = body.email.strip().lower()
    await cognito_confirm_sign_up(email=normalized_email, code=body.code)

    user = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if user is not None:
        user.is_active = True
        await append_audit_record(
            session,
            actor_user_id=user.id,
            actor_role=user.role_enum.value,
            action="auth.email_verified",
            resource_type="user",
            resource_id=str(user.id),
            district_code=user.district_code,
            provenance=DataProvenance.VERIFIED,
            payload={"email": user.email, "provider": "aws_cognito"},
        )
        await session.commit()

    return CognitoConfirmResponse(
        email=normalized_email,
        verified=True,
        message="Email verified! You can sign in now.",
    )


@router.post("/auth/cognito/resend", response_model=CognitoRegisterResponse)
async def resend_cognito_code(
    request: Request,
    body: CognitoResendRequest,
) -> CognitoRegisterResponse:
    enforce_rate_limit(
        request,
        scope="auth_cognito_resend",
        limit=10,
        window_seconds=60,
    )
    normalized_email = body.email.strip().lower()
    await cognito_resend_code(email=normalized_email)
    return CognitoRegisterResponse(
        email=normalized_email,
        email_verification_required=True,
        message="A new verification code was sent to your email.",
    )


@router.post("/auth/cognito/login", response_model=AuthTokenResponse)
async def login_with_cognito(
    request: Request,
    body: LoginRequest,
    session: AsyncSession = Depends(get_db_session),
) -> AuthTokenResponse:
    settings = get_settings()
    enforce_rate_limit(
        request,
        scope="auth_cognito_login",
        limit=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    normalized_email = body.email.strip().lower()
    user = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()

    # Keep pre-seeded @frostline.in demo accounts working untouched alongside Cognito OTP accounts.
    # Cognito users store a random 48-byte sentinel hash, so they can never bypass Cognito OTP.
    if (
        user is not None
        and user.is_active
        and normalized_email.endswith("@frostline.in")
        and verify_password(body.password, user.password_hash)
    ):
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
            payload={"email": user.email, "provider": "local_demo"},
        )
        await session.commit()
        await session.refresh(user)
        tokens.user = to_user_response(user)
        return tokens

    claims = await cognito_login(email=normalized_email, password=body.password)

    user = (
        await session.execute(select(User).where(User.email == normalized_email))
    ).scalar_one_or_none()
    if user is None:
        # Provision citizen account automatically if created directly in Cognito console.
        district = await session.get(District, settings.default_district_code)
        user = User(
            email=normalized_email,
            full_name=str(claims.get("name") or normalized_email.split("@")[0]),
            password_hash=hash_password(generate_unusable_password_sentinel()),
            role=UserRole.CITIZEN.value,
            district_code=district.code if district else None,
            is_active=True,
        )
        session.add(user)
        await session.flush()
    elif not user.is_active:
        user.is_active = True
        await session.flush()

    tokens, _ = await _issue_token_pair(session, user=user)
    await append_audit_record(
        session,
        actor_user_id=user.id,
        actor_role=user.role_enum.value,
        action="auth.cognito_login",
        resource_type="user",
        resource_id=str(user.id),
        district_code=user.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={"email": user.email, "provider": "aws_cognito"},
    )
    await session.commit()
    await session.refresh(user)
    tokens.user = to_user_response(user)
    return tokens


@router.post(
    "/auth/register",
    response_model=AuthTokenResponse,
    status_code=status.HTTP_201_CREATED,
)
async def register(
    request: Request,
    body: RegisterRequest,
    session: AsyncSession = Depends(get_db_session),
) -> AuthTokenResponse:
    settings = get_settings()
    if settings.cognito_enabled:
        raise AppError(
            code="email_verification_required",
            message="Please sign up with email verification.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    enforce_rate_limit(
        request,
        scope="auth_register",
        limit=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    return await register_user(
        session,
        email=body.email,
        full_name=body.full_name,
        password=body.password,
        district_code=body.district_code,
        requested_role=body.role,
    )


@router.post("/auth/login", response_model=AuthTokenResponse)
async def login(
    request: Request,
    body: LoginRequest,
    session: AsyncSession = Depends(get_db_session),
) -> AuthTokenResponse:
    settings = get_settings()
    enforce_rate_limit(
        request,
        scope="auth_login",
        limit=settings.auth_rate_limit_per_minute,
        window_seconds=60,
    )
    return await login_user(session, email=body.email, password=body.password)


@router.post("/auth/refresh", response_model=AuthTokenResponse)
async def refresh(
    request: Request,
    body: RefreshRequest,
    session: AsyncSession = Depends(get_db_session),
) -> AuthTokenResponse:
    settings = get_settings()
    enforce_rate_limit(
        request,
        scope="auth_refresh",
        limit=settings.auth_rate_limit_per_minute * 2,
        window_seconds=60,
    )
    return await rotate_refresh_token(session, raw_refresh_token=body.refresh_token)


@router.post("/auth/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    body: LogoutRequest,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    await logout_user(session, current_user=current_user, raw_refresh_token=body.refresh_token)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/auth/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)) -> UserResponse:
    return to_user_response(current_user)


@router.get("/users/{user_id}", response_model=UserResponse)
async def get_user_profile(
    user_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> UserResponse:
    if current_user.role_enum != UserRole.ADMIN and current_user.id != user_id:
        raise AppError(
            code="forbidden_user_access",
            message="You are not authorized to access another user's profile.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    target = await session.get(User, user_id)
    if target is None:
        raise AppError(
            code="user_not_found",
            message="User not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return to_user_response(target)


@router.get("/admin/users", response_model=UsersListResponse)
async def list_users_admin(
    _: User = Depends(require_roles(UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> UsersListResponse:
    total = (await session.execute(select(func.count(User.id)))).scalar_one()
    rows = (await session.execute(select(User).order_by(User.created_at.asc()))).scalars().all()
    return UsersListResponse(items=[to_user_response(row) for row in rows], total=total)


@router.patch("/admin/users/{user_id}/role", response_model=UserResponse)
async def update_user_role_admin(
    user_id: uuid.UUID,
    body: UpdateUserRoleRequest,
    admin_user: User = Depends(require_roles(UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> UserResponse:
    target = await session.get(User, user_id)
    if target is None:
        raise AppError(
            code="user_not_found",
            message="User not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    if body.district_code is not None:
        district = await session.get(District, body.district_code)
        if district is None:
            raise AppError(
                code="invalid_district",
                message=f"Unknown operational district '{body.district_code}'.",
                status_code=status.HTTP_400_BAD_REQUEST,
            )

    previous_role = target.role_enum.value
    previous_district = target.district_code
    target.role = body.role.value
    target.district_code = body.district_code

    await append_audit_record(
        session,
        actor_user_id=admin_user.id,
        actor_role=admin_user.role_enum.value,
        action="admin.user_role_updated",
        resource_type="user",
        resource_id=str(target.id),
        district_code=target.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={
            "previous_role": previous_role,
            "new_role": target.role,
            "previous_district": previous_district,
            "new_district": target.district_code,
        },
    )
    await session.commit()
    await session.refresh(target)
    return to_user_response(target)


@router.get("/districts/{district_code}/access-check", response_model=DistrictScopeCheckResponse)
async def check_district_access(
    district_code: str,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> DistrictScopeCheckResponse:
    district = await session.get(District, district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(current_user, district.code)
    return DistrictScopeCheckResponse(
        district_code=district.code,
        district_name=district.name,
        region_code=district.region_code,
        access_granted=True,
        actor_role=current_user.role_enum,
    )
