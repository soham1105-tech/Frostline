"""Versioned schemas for transactional outbox events, publishing, replay, and SSE delivery."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from frostline.core.provenance import DataProvenance
from frostline.events.models import EventSeverity, OutboxStatus


class DomainEventEnvelope(BaseModel):
    """Canonical versioned event contract emitted to SSE clients and EventBridge."""

    sequence_no: int
    event_id: uuid.UUID
    schema_version: str = "1.0"
    event_type: str
    district_code: str
    aggregate_type: str
    aggregate_id: str
    severity: EventSeverity
    provenance: DataProvenance
    correlation_id: str
    causation_id: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class OutboxEventItem(DomainEventEnvelope):
    status: OutboxStatus
    attempt_count: int
    max_attempts: int
    next_attempt_at: datetime
    published_at: datetime | None = None
    last_error: str | None = None


class OutboxListResponse(BaseModel):
    district_code: str
    counts: dict[str, int]
    items: list[OutboxEventItem]


class RecentEventsResponse(BaseModel):
    district_code: str
    after_sequence_no: int
    latest_sequence_no: int
    server_time: datetime
    items: list[DomainEventEnvelope]


class OutboxPublishResult(BaseModel):
    attempted: int
    published: int
    failed: int
    dead_lettered: int
    publisher_backend: str


class OutboxReplayRequest(BaseModel):
    event_ids: list[uuid.UUID] | None = Field(
        default=None,
        description="Specific event IDs to replay; if omitted, replays dead_letter/failed events.",
    )
    reason: str = Field(default="Manual operator replay", min_length=3, max_length=300)


class OutboxReplayResponse(BaseModel):
    district_code: str
    replayed_count: int
    replayed_event_ids: list[uuid.UUID]


class ConsumerProcessResult(BaseModel):
    consumer_name: str
    event_id: uuid.UUID
    duplicate_ignored: bool
    result_summary: dict[str, Any] = Field(default_factory=dict)
