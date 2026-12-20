"""Transactional outbox writer, EventBridge/local publisher, DLQ replay & idempotent consumer."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

import boto3
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.core.config import get_settings
from frostline.core.logging import get_current_log_context
from frostline.core.provenance import DataProvenance
from frostline.core.telemetry import get_tracer
from frostline.db.models import User
from frostline.events.broker import operational_broker
from frostline.events.models import DomainOutboxEvent, EventSeverity, OutboxStatus, ProcessedEvent
from frostline.events.schemas import (
    ConsumerProcessResult,
    DomainEventEnvelope,
    OutboxEventItem,
    OutboxPublishResult,
    OutboxReplayResponse,
)

logger = logging.getLogger(__name__)


class EventPublisher(Protocol):
    """Transport abstraction for publishing committed outbox events."""

    backend_name: str

    async def publish(self, event: DomainOutboxEvent) -> None: ...


class LocalBrokerPublisher:
    """In-process publisher for development/testing; wakes local SSE subscribers."""

    backend_name = "local_broker"

    async def publish(self, event: DomainOutboxEvent) -> None:
        operational_broker.notify(event.district_code, event.sequence_no)


class EventBridgePublisher:
    """Amazon EventBridge publisher using PutEvents with versioned FROSTLINE envelope."""

    backend_name = "aws_eventbridge"

    def __init__(
        self,
        *,
        bus_name: str,
        region_name: str,
        endpoint_url: str | None = None,
    ) -> None:
        self._bus_name = bus_name
        self._region_name = region_name
        self._endpoint_url = endpoint_url

    def _put_sync(self, event: DomainOutboxEvent) -> None:
        kwargs: dict[str, Any] = {"region_name": self._region_name}
        if self._endpoint_url:
            kwargs["endpoint_url"] = self._endpoint_url
        client = boto3.client("events", **kwargs)
        envelope = to_event_envelope(event).model_dump(mode="json")
        resp = client.put_events(
            Entries=[
                {
                    "Source": "frostline.platform",
                    "DetailType": f"frostline.v{event.schema_version}.{event.event_type}",
                    "EventBusName": self._bus_name,
                    "Detail": json.dumps(envelope, default=str),
                    "Time": event.created_at,
                }
            ]
        )
        if resp.get("FailedEntryCount", 0) > 0:
            entries = resp.get("Entries") or [{}]
            err_code = entries[0].get("ErrorCode", "PutEventsFailed")
            err_msg = entries[0].get("ErrorMessage", "Unknown EventBridge failure")
            raise RuntimeError(f"EventBridge {err_code}: {err_msg}")

    async def publish(self, event: DomainOutboxEvent) -> None:
        await asyncio.to_thread(self._put_sync, event)
        operational_broker.notify(event.district_code, event.sequence_no)


def resolve_event_publisher() -> EventPublisher:
    settings = get_settings()
    if settings.eventbridge_bus_name:
        return EventBridgePublisher(
            bus_name=settings.eventbridge_bus_name,
            region_name=settings.aws_region,
            endpoint_url=settings.aws_endpoint_url,
        )
    return LocalBrokerPublisher()


def to_event_envelope(event: DomainOutboxEvent) -> DomainEventEnvelope:
    return DomainEventEnvelope(
        sequence_no=event.sequence_no,
        event_id=event.event_id,
        schema_version=event.schema_version,
        event_type=event.event_type,
        district_code=event.district_code,
        aggregate_type=event.aggregate_type,
        aggregate_id=event.aggregate_id,
        severity=EventSeverity(event.severity),
        provenance=DataProvenance(event.provenance),
        correlation_id=event.correlation_id,
        causation_id=event.causation_id,
        payload=event.payload or {},
        created_at=event.created_at,
    )


def to_outbox_item(event: DomainOutboxEvent) -> OutboxEventItem:
    return OutboxEventItem(
        **to_event_envelope(event).model_dump(),
        status=OutboxStatus(event.status),
        attempt_count=event.attempt_count,
        max_attempts=event.max_attempts,
        next_attempt_at=event.next_attempt_at,
        published_at=event.published_at,
        last_error=event.last_error,
    )


def compute_retry_backoff_seconds(attempt_count: int) -> int:
    """Bounded exponential backoff for failed outbox deliveries (5s, 10s, 20s, 40s ... max 600s)."""
    return min(600, int(5 * (2 ** max(0, attempt_count - 1))))


async def enqueue_domain_event(
    session: AsyncSession,
    *,
    event_type: str,
    district_code: str,
    aggregate_type: str,
    aggregate_id: str,
    provenance: DataProvenance | str,
    payload: dict[str, Any],
    severity: EventSeverity | str = EventSeverity.INFO,
    correlation_id: str | None = None,
    causation_id: str | None = None,
    actor_user_id: uuid.UUID | None = None,
    schema_version: str = "1.0",
    max_attempts: int | None = None,
) -> DomainOutboxEvent:
    """Insert an outbox event inside the caller's active database transaction (do NOT commit)."""
    settings = get_settings()
    now = datetime.now(UTC)
    prov_val = provenance.value if isinstance(provenance, DataProvenance) else str(provenance)
    sev_val = severity.value if isinstance(severity, EventSeverity) else str(severity)
    log_ctx = get_current_log_context()
    corr = (correlation_id or log_ctx.get("correlation_id") or str(uuid.uuid4()))[:64]

    with get_tracer("frostline.events").start_as_current_span(
        "outbox.enqueue",
        attributes={
            "frostline.event_type": event_type,
            "frostline.district_code": district_code,
            "frostline.aggregate_type": aggregate_type,
            "frostline.correlation_id": corr,
        },
    ):
        row = DomainOutboxEvent(
            event_id=uuid.uuid4(),
            schema_version=schema_version,
            event_type=event_type,
            district_code=district_code,
            aggregate_type=aggregate_type,
            aggregate_id=str(aggregate_id)[:128],
            severity=sev_val,
            provenance=prov_val,
            correlation_id=corr,
            causation_id=causation_id[:64] if causation_id else None,
            actor_user_id=actor_user_id,
            payload=payload,
            status=OutboxStatus.PENDING.value,
            attempt_count=0,
            max_attempts=max_attempts if max_attempts is not None else settings.outbox_max_attempts,
            next_attempt_at=now,
            created_at=now,
        )
        session.add(row)
        return row


async def publish_pending_outbox_events(
    session: AsyncSession,
    *,
    district_code: str | None = None,
    publisher: EventPublisher | None = None,
    batch_size: int | None = None,
) -> OutboxPublishResult:
    """Claim due pending/failed outbox rows with FOR UPDATE SKIP LOCKED and publish them."""
    settings = get_settings()
    pub = publisher or resolve_event_publisher()
    limit = batch_size or settings.outbox_batch_size
    now = datetime.now(UTC)

    stmt = (
        select(DomainOutboxEvent)
        .where(
            DomainOutboxEvent.status.in_(
                [OutboxStatus.PENDING.value, OutboxStatus.FAILED.value]
            )
        )
        .where(DomainOutboxEvent.next_attempt_at <= now)
        .order_by(DomainOutboxEvent.sequence_no.asc())
        .limit(limit)
        .with_for_update(skip_locked=True)
    )
    if district_code:
        stmt = stmt.where(DomainOutboxEvent.district_code == district_code)

    rows = (await session.execute(stmt)).scalars().all()
    published = 0
    failed = 0
    dead_lettered = 0

    for row in rows:
        try:
            await pub.publish(row)
            row.status = OutboxStatus.PUBLISHED.value
            row.published_at = datetime.now(UTC)
            row.last_error = None
            published += 1
        except Exception as exc:  # noqa: BLE001
            row.attempt_count += 1
            row.last_error = f"{type(exc).__name__}: {str(exc)[:500]}"
            if row.attempt_count >= row.max_attempts:
                row.status = OutboxStatus.DEAD_LETTER.value
                dead_lettered += 1
            else:
                row.status = OutboxStatus.FAILED.value
                delay = compute_retry_backoff_seconds(row.attempt_count)
                row.next_attempt_at = datetime.now(UTC) + timedelta(seconds=delay)
                failed += 1
            logger.warning(
                "Outbox event delivery failed: event_id=%s attempt=%d/%d status=%s err=%s",
                row.event_id,
                row.attempt_count,
                row.max_attempts,
                row.status,
                row.last_error,
            )

    await session.commit()
    return OutboxPublishResult(
        attempted=len(rows),
        published=published,
        failed=failed,
        dead_lettered=dead_lettered,
        publisher_backend=getattr(pub, "backend_name", type(pub).__name__),
    )


async def replay_outbox_events(
    session: AsyncSession,
    *,
    district_code: str,
    actor: User,
    event_ids: list[uuid.UUID] | None = None,
    reason: str = "Manual operator replay",
) -> OutboxReplayResponse:
    """Reset dead_letter / failed (or explicitly selected) outbox rows back to pending."""
    now = datetime.now(UTC)
    stmt = select(DomainOutboxEvent).where(DomainOutboxEvent.district_code == district_code)
    if event_ids:
        stmt = stmt.where(DomainOutboxEvent.event_id.in_(event_ids))
    else:
        stmt = stmt.where(
            DomainOutboxEvent.status.in_(
                [OutboxStatus.DEAD_LETTER.value, OutboxStatus.FAILED.value]
            )
        )
    rows = (
        await session.execute(stmt.order_by(DomainOutboxEvent.sequence_no.asc()))
    ).scalars().all()
    replayed_ids: list[uuid.UUID] = []

    for row in rows:
        row.status = OutboxStatus.PENDING.value
        row.attempt_count = 0
        row.next_attempt_at = now
        row.last_error = None
        replayed_ids.append(row.event_id)

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="events.outbox_replayed",
        resource_type="domain_outbox",
        resource_id=district_code,
        district_code=district_code,
        provenance=DataProvenance.VERIFIED,
        payload={
            "replayed_count": len(replayed_ids),
            "replayed_event_ids": [str(eid) for eid in replayed_ids[:50]],
            "reason": reason,
        },
    )
    await session.commit()
    return OutboxReplayResponse(
        district_code=district_code,
        replayed_count=len(replayed_ids),
        replayed_event_ids=replayed_ids,
    )


async def get_outbox_status_counts(
    session: AsyncSession,
    *,
    district_code: str,
) -> dict[str, int]:
    rows = (
        await session.execute(
            select(DomainOutboxEvent.status, func.count(DomainOutboxEvent.sequence_no))
            .where(DomainOutboxEvent.district_code == district_code)
            .group_by(DomainOutboxEvent.status)
        )
    ).all()
    counts = {s.value: 0 for s in OutboxStatus}
    for st, cnt in rows:
        counts[str(st)] = int(cnt)
    return counts


async def consume_event_idempotently(
    session: AsyncSession,
    *,
    consumer_name: str,
    event: DomainOutboxEvent,
    handler: Callable[[AsyncSession, DomainOutboxEvent], Awaitable[dict[str, Any] | None]],
) -> ConsumerProcessResult:
    """Guarantee at-most-once side effects per (consumer_name, event_id) on redelivery."""
    marker = ProcessedEvent(
        consumer_name=consumer_name,
        event_id=event.event_id,
        event_type=event.event_type,
        district_code=event.district_code,
        status="processed",
        result_summary={},
        processed_at=datetime.now(UTC),
    )
    try:
        async with session.begin_nested():
            session.add(marker)
            await session.flush()
            summary = await handler(session, event) or {}
            marker.result_summary = summary
    except IntegrityError:
        return ConsumerProcessResult(
            consumer_name=consumer_name,
            event_id=event.event_id,
            duplicate_ignored=True,
            result_summary={},
        )

    await session.commit()
    return ConsumerProcessResult(
        consumer_name=consumer_name,
        event_id=event.event_id,
        duplicate_ignored=False,
        result_summary=marker.result_summary,
    )
