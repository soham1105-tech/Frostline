"""Pydantic schemas for Community Network reports, validations, and citizen warnings."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from frostline.community.models import ReportCategory, ReportSeverity, VerificationStatus
from frostline.core.provenance import DataProvenance


class CommunityReportCreateRequest(BaseModel):
    district_code: str = Field(default="IN-HP-LS", min_length=2, max_length=32)
    settlement_code: str | None = Field(default=None, max_length=40)
    category: ReportCategory
    severity: ReportSeverity = ReportSeverity.MEDIUM
    title: str = Field(..., min_length=4, max_length=200)
    description: str = Field(..., min_length=6, max_length=2000)
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    client_created_at: datetime | None = None


class CommunityReportResponse(BaseModel):
    id: uuid.UUID
    district_code: str
    settlement_code: str | None
    reporter_user_id: uuid.UUID
    idempotency_key: str
    category: ReportCategory
    severity: ReportSeverity
    title: str
    description: str
    latitude: float
    longitude: float
    verification_status: VerificationStatus
    provenance: DataProvenance
    confirm_count: int
    deny_count: int
    possible_duplicate_of_id: uuid.UUID | None
    version: int
    verified_by_user_id: uuid.UUID | None
    verified_at: datetime | None
    verification_notes: str | None
    client_created_at: datetime | None
    created_at: datetime
    updated_at: datetime
    idempotent_replay: bool = False


class ReportValidationRequest(BaseModel):
    vote: Literal["confirm", "deny"]
    note: str | None = Field(default=None, max_length=300)


class ReportVerifyRequest(BaseModel):
    verification_status: Literal["responder_verified", "rejected"]
    expected_version: int = Field(..., ge=1)
    notes: str = Field(..., min_length=3, max_length=500)


class CitizenWarningItem(BaseModel):
    id: str
    kind: Literal["operational_alert", "road_pass_closure", "weather_advisory"]
    severity: str
    settlement_code: str | None
    title: str
    guidance: str
    provenance: DataProvenance
    updated_at: datetime


class CitizenWarningsResponse(BaseModel):
    district_code: str
    generated_at: datetime
    items: list[CitizenWarningItem]


class DistrictCitizenSummary(BaseModel):
    id: uuid.UUID
    full_name: str
    email: str
    district_code: str | None
    last_settlement_code: str | None = None
    reports_count: int = 0


class AreaMessageCreateRequest(BaseModel):
    district_code: str = Field(default="IN-HP-LS", min_length=2, max_length=32)
    settlement_code: str | None = Field(default=None, max_length=40)
    recipient_user_id: uuid.UUID | None = None
    message_text: str = Field(..., min_length=1, max_length=1000)


class AreaMessageResponse(BaseModel):
    id: uuid.UUID
    district_code: str
    settlement_code: str | None
    sender_user_id: uuid.UUID
    sender_name: str
    sender_role: str
    recipient_user_id: uuid.UUID | None
    message_text: str
    created_at: datetime
