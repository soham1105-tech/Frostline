"""Pydantic schemas for authentication, user profiles, and RBAC."""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from frostline.db.models import UserRole


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")

    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    password: str = Field(min_length=10, max_length=128)
    district_code: str | None = Field(default="IN-HP-LS", max_length=32)
    role: str | None = Field(default=None, max_length=32)


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=16, max_length=512)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=16, max_length=512)


class UserResponse(BaseModel):
    id: uuid.UUID
    email: EmailStr
    full_name: str
    role: UserRole
    district_code: str | None
    is_active: bool
    created_at: datetime


class AuthTokenResponse(BaseModel):
    token_type: str = "bearer"  # noqa: S105
    access_token: str
    refresh_token: str
    expires_in_seconds: int
    user: UserResponse


class UpdateUserRoleRequest(BaseModel):
    role: UserRole
    district_code: str | None = Field(default=None, max_length=32)


class UsersListResponse(BaseModel):
    items: list[UserResponse]
    total: int


class DistrictScopeCheckResponse(BaseModel):
    district_code: str
    district_name: str
    region_code: str
    access_granted: bool
    actor_role: UserRole


class AuthConfigResponse(BaseModel):
    cognito_enabled: bool
    email_verification_required: bool


class CognitoRegisterResponse(BaseModel):
    email: EmailStr
    email_verification_required: bool = True
    message: str


class CognitoConfirmRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=4, max_length=12)


class CognitoConfirmResponse(BaseModel):
    email: EmailStr
    verified: bool = True
    message: str


class CognitoResendRequest(BaseModel):
    email: EmailStr
