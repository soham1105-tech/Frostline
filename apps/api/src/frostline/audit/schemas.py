"""Audit ledger response schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel

from frostline.core.provenance import DataProvenance


class AuditEntryResponse(BaseModel):
    sequence_no: int
    event_id: uuid.UUID
    actor_user_id: uuid.UUID | None
    actor_role: str
    action: str
    resource_type: str
    resource_id: str | None
    district_code: str | None
    provenance: DataProvenance
    payload: dict[str, Any]
    previous_hash: str | None
    record_hash: str
    created_at: datetime


class AuditEntriesListResponse(BaseModel):
    items: list[AuditEntryResponse]
    total: int


class AuditVerificationResponse(BaseModel):
    valid: bool
    records: int
    final_hash: str | None
    failed_sequence_no: int | None = None
    reason: str | None = None
