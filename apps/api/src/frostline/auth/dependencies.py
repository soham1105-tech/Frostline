"""FastAPI authentication, RBAC, and district-scope dependencies."""

from __future__ import annotations

import uuid
from collections.abc import Callable

import jwt
from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.core.errors import AppError
from frostline.core.security import decode_access_token
from frostline.db.models import User, UserRole
from frostline.db.session import get_db_session

_bearer_scheme = HTTPBearer(auto_error=False)


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer_scheme),
    session: AsyncSession = Depends(get_db_session),
) -> User:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise AppError(
            code="authentication_required",
            message="Valid Bearer access token required.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = uuid.UUID(str(payload["sub"]))
    except (jwt.PyJWTError, KeyError, ValueError) as exc:
        raise AppError(
            code="invalid_access_token",
            message="Access token is invalid or expired.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc

    user = await session.get(User, user_id)
    if user is None or not user.is_active:
        raise AppError(
            code="inactive_or_unknown_user",
            message="Authenticated account is not active.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return user


def require_roles(*allowed_roles: UserRole) -> Callable[..., User]:
    allowed_values = {role.value for role in allowed_roles}

    async def _guard(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role_enum.value not in allowed_values:
            raise AppError(
                code="insufficient_permissions",
                message="Your role does not permit this operation.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return current_user

    return _guard


def assert_district_scope(user: User, district_code: str) -> None:
    """Enforce district-level scoping to prevent cross-district IDOR."""
    if user.role_enum == UserRole.ADMIN:
        return
    if user.district_code != district_code:
        raise AppError(
            code="district_scope_forbidden",
            message=f"Access to district '{district_code}' is outside your authorized scope.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
