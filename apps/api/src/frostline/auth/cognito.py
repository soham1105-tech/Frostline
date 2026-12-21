"""Amazon Cognito User Pool email-OTP authentication + RS256 JWKS verification."""

from __future__ import annotations

import asyncio
import logging
import secrets
from functools import lru_cache
from typing import Any

import boto3
import jwt
from botocore.exceptions import BotoCoreError, ClientError
from fastapi import status

from frostline.core.config import get_settings
from frostline.core.errors import AppError

logger = logging.getLogger(__name__)


def _cognito_client(region: str) -> Any:
    return boto3.client("cognito-idp", region_name=region)


@lru_cache(maxsize=4)
def _get_jwks_client(region: str, user_pool_id: str) -> jwt.PyJWKClient:
    jwks_url = (
        f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}/.well-known/jwks.json"
    )
    return jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600)


def verify_cognito_id_token(
    id_token: str,
    *,
    region: str,
    user_pool_id: str,
    client_id: str,
) -> dict[str, Any]:
    """Verify Cognito RS256 ID token signature, issuer, audience, expiry & email_verified."""
    issuer = f"https://cognito-idp.{region}.amazonaws.com/{user_pool_id}"
    try:
        jwks_client = _get_jwks_client(region, user_pool_id)
        signing_key = jwks_client.get_signing_key_from_jwt(id_token)
        claims = jwt.decode(
            id_token,
            signing_key.key,
            algorithms=["RS256"],
            audience=client_id,
            issuer=issuer,
            options={"require": ["exp", "iat", "sub", "aud", "iss"]},
        )
    except jwt.PyJWTError as exc:
        logger.warning("Cognito ID token verification failed: %s", type(exc).__name__)
        raise AppError(
            code="invalid_cognito_token",
            message="Email sign-in token could not be verified.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        ) from exc

    if claims.get("token_use") != "id":
        raise AppError(
            code="invalid_token_use",
            message="Expected a Cognito identity token.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    if not claims.get("email_verified"):
        raise AppError(
            code="email_not_verified",
            message="Please verify your email address with the 6-digit code first.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return claims


def _require_cognito_settings() -> tuple[str, str, str]:
    settings = get_settings()
    if not settings.cognito_user_pool_id or not settings.cognito_client_id:
        raise AppError(
            code="cognito_unconfigured",
            message="Email verification sign-in is not enabled on this server.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )
    return settings.aws_region, settings.cognito_user_pool_id, settings.cognito_client_id


def _map_cognito_error(exc: ClientError, *, fallback_code: str = "cognito_error") -> AppError:
    err = exc.response.get("Error", {})
    code = err.get("Code", "")
    msg = err.get("Message", "Authentication request failed.")

    if code == "UsernameExistsException":
        return AppError(
            code="email_already_registered",
            message="An account with this email already exists. Try signing in.",
            status_code=status.HTTP_409_CONFLICT,
        )
    if code == "UserNotConfirmedException":
        return AppError(
            code="email_not_verified",
            message="Please verify your email using the 6-digit code we sent you.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if code in {"CodeMismatchException", "ExpiredCodeException"}:
        return AppError(
            code="invalid_verification_code",
            message="That code is wrong or expired. Check your email or request a new code.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if code in {"NotAuthorizedException", "UserNotFoundException"}:
        return AppError(
            code="invalid_credentials",
            message="Invalid email or password.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    if code == "InvalidPasswordException":
        return AppError(
            code="weak_password",
            message=msg,
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    if code in {"LimitExceededException", "TooManyRequestsException"}:
        return AppError(
            code="rate_limit_exceeded",
            message="Too many attempts. Please wait a minute and try again.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    logger.warning("Cognito ClientError code=%s message=%s", code, msg)
    return AppError(
        code=fallback_code,
        message="Unable to complete email verification right now. Please try again.",
        status_code=status.HTTP_502_BAD_GATEWAY,
    )


async def cognito_sign_up(*, email: str, password: str, full_name: str) -> dict[str, Any]:
    region, _pool_id, client_id = _require_cognito_settings()

    def _call() -> dict[str, Any]:
        return _cognito_client(region).sign_up(
            ClientId=client_id,
            Username=email,
            Password=password,
            UserAttributes=[
                {"Name": "email", "Value": email},
                {"Name": "name", "Value": full_name},
            ],
        )

    try:
        return await asyncio.to_thread(_call)
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    except BotoCoreError as exc:
        raise AppError(
            code="cognito_unavailable",
            message="Email verification service is temporarily unreachable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc


async def cognito_confirm_sign_up(*, email: str, code: str) -> None:
    region, _pool_id, client_id = _require_cognito_settings()

    def _call() -> None:
        _cognito_client(region).confirm_sign_up(
            ClientId=client_id,
            Username=email,
            ConfirmationCode=code.strip(),
        )

    try:
        await asyncio.to_thread(_call)
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    except BotoCoreError as exc:
        raise AppError(
            code="cognito_unavailable",
            message="Email verification service is temporarily unreachable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc


async def cognito_resend_code(*, email: str) -> None:
    region, _pool_id, client_id = _require_cognito_settings()

    def _call() -> None:
        _cognito_client(region).resend_confirmation_code(
            ClientId=client_id,
            Username=email,
        )

    try:
        await asyncio.to_thread(_call)
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    except BotoCoreError as exc:
        raise AppError(
            code="cognito_unavailable",
            message="Email verification service is temporarily unreachable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc


async def cognito_login(*, email: str, password: str) -> dict[str, Any]:
    """Authenticate against Cognito USER_PASSWORD_AUTH and verify the returned RS256 ID token."""
    region, pool_id, client_id = _require_cognito_settings()

    def _call() -> dict[str, Any]:
        return _cognito_client(region).initiate_auth(
            AuthFlow="USER_PASSWORD_AUTH",
            ClientId=client_id,
            AuthParameters={"USERNAME": email, "PASSWORD": password},
        )

    try:
        resp = await asyncio.to_thread(_call)
    except ClientError as exc:
        raise _map_cognito_error(exc) from exc
    except BotoCoreError as exc:
        raise AppError(
            code="cognito_unavailable",
            message="Email verification service is temporarily unreachable.",
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc

    auth_result = resp.get("AuthenticationResult") or {}
    id_token = auth_result.get("IdToken")
    if not id_token:
        raise AppError(
            code="cognito_challenge_required",
            message="Additional verification is required to complete sign-in.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )
    return verify_cognito_id_token(
        id_token,
        region=region,
        user_pool_id=pool_id,
        client_id=client_id,
    )


def generate_unusable_password_sentinel() -> str:
    """Random high-entropy secret hashed into local DB so Cognito users cannot bypass OTP login."""
    return secrets.token_urlsafe(48)
