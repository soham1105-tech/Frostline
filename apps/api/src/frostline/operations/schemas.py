"""Pydantic schemas for Operational Alerts and Action Lifecycle."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from frostline.core.provenance import DataProvenance
from frostline.operations.models import ActionStatus, AlertStatus


class AlertResponse(BaseModel):
    id: uuid.UUID
    district_code: str
    settlement_code: str
    alert_type: str
    severity: str
    status: AlertStatus
    dedupe_key: str
    title: str
    explanation: str
    evidence: dict[str, Any]
    provenance: DataProvenance
    created_at: datetime
    last_evaluated_at: datetime
    resolved_at: datetime | None


class AlertEvaluationResponse(BaseModel):
    district_code: str
    evaluated_at: datetime
    created_count: int
    updated_count: int
    active_alerts: list[AlertResponse]


class ActionCreateRequest(BaseModel):
    district_code: str = Field(default="IN-HP-LS", min_length=2, max_length=32)
    settlement_code: str = Field(..., min_length=2, max_length=40)
    alert_id: uuid.UUID | None = None
    action_type: str = Field(..., min_length=2, max_length=48)
    title: str = Field(..., min_length=3, max_length=200)
    description: str = Field(..., min_length=5, max_length=1000)
    assigned_to_user_id: uuid.UUID | None = None


class ActionTransitionRequest(BaseModel):
    to_status: ActionStatus
    expected_version: int = Field(..., ge=1)
    notes: str | None = Field(default=None, max_length=1000)
    evidence: dict[str, Any] = Field(default_factory=dict)
    human_approval_confirmed: bool = False


class ActionHistoryItem(BaseModel):
    id: uuid.UUID
    from_status: str | None
    to_status: ActionStatus
    actor_user_id: uuid.UUID | None
    actor_role: str
    notes: str | None
    evidence: dict[str, Any]
    human_approval_confirmed: bool
    created_at: datetime


class ActionResponse(BaseModel):
    id: uuid.UUID
    district_code: str
    settlement_code: str
    alert_id: uuid.UUID | None
    action_type: str
    title: str
    description: str
    status: ActionStatus
    version: int
    assigned_to_user_id: uuid.UUID | None
    created_by_user_id: uuid.UUID | None
    dispatch_approved_by_user_id: uuid.UUID | None
    closure_approved_by_user_id: uuid.UUID | None
    provenance: DataProvenance
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None
    history: list[ActionHistoryItem]
