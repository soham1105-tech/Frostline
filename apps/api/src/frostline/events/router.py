"""District-scoped operational SSE stream, missed-event catch-up, and outbox management routes."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Header, Query, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.auth.dependencies import assert_district_scope, require_roles
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session, get_session_factory
from frostline.events.broker import operational_broker
from frostline.events.models import DomainOutboxEvent, OutboxStatus
from frostline.events.publisher import (
    get_outbox_status_counts,
    publish_pending_outbox_events,
    replay_outbox_events,
    to_event_envelope,
    to_outbox_item,
)
from frostline.events.schemas import (
    OutboxListResponse,
    OutboxPublishResult,
    OutboxReplayRequest,
    OutboxReplayResponse,
    RecentEventsResponse,
)

router = APIRouter(prefix="/events", tags=["events"])


async def _ensure_district(session: AsyncSession, district_code: str) -> District:
    district = await session.get(District, district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return district


def _parse_cursor(last_event_id_header: str | None, last_event_id_query: int | None) -> int:
    if last_event_id_query is not None and last_event_id_query >= 0:
        return last_event_id_query
    if last_event_id_header:
        raw = last_event_id_header.strip()
        if raw.isdigit():
            return int(raw)
    return 0


def _format_sse_frame(
    *,
    event_name: str,
    data: dict,
    event_id: int | None = None,
    retry_ms: int | None = None,
) -> str:
    lines: list[str] = []
    if retry_ms is not None:
        lines.append(f"retry: {retry_ms}")
    if event_id is not None:
        lines.append(f"id: {event_id}")
    lines.append(f"event: {event_name}")
    lines.append(f"data: {json.dumps(data, default=str)}")
    return "\n".join(lines) + "\n\n"


@router.get("/districts/{district_code}/stream")
async def stream_district_operational_events(
    district_code: str,
    request: Request,
    last_event_id_query: int | None = Query(default=None, alias="last_event_id", ge=0),
    once: bool = Query(
        default=False,
        description="Emit initial catch-up events and close immediately (useful for probes/tests).",
    ),
    limit: int = Query(default=100, ge=1, le=500),
    last_event_id_header: str | None = Header(default=None, alias="Last-Event-ID"),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    """District-scoped operational SSE stream with Last-Event-ID missed-event recovery."""
    await _ensure_district(session, district_code)
    assert_district_scope(actor, district_code)

    initial_cursor = _parse_cursor(last_event_id_header, last_event_id_query)
    settings = get_settings()

    # Fetch initial catch-up batch using request session before returning StreamingResponse
    initial_rows = (
        await session.execute(
            select(DomainOutboxEvent)
            .where(DomainOutboxEvent.district_code == district_code)
            .where(DomainOutboxEvent.sequence_no > initial_cursor)
            .order_by(DomainOutboxEvent.sequence_no.asc())
            .limit(limit)
        )
    ).scalars().all()
    initial_envelopes = [to_event_envelope(r).model_dump(mode="json") for r in initial_rows]

    async def _event_generator() -> AsyncGenerator[str, None]:
        cursor = initial_cursor
        connected_payload = {
            "district_code": district_code,
            "resumed_after_sequence_no": initial_cursor,
            "replayed_count": len(initial_envelopes),
            "server_time": datetime.now(UTC).isoformat(),
        }
        yield _format_sse_frame(
            event_name="connected",
            data=connected_payload,
            retry_ms=3000,
        )

        for env in initial_envelopes:
            seq = int(env["sequence_no"])
            cursor = max(cursor, seq)
            yield _format_sse_frame(
                event_name=str(env["event_type"]),
                data=env,
                event_id=seq,
            )

        if once:
            return

        queue = operational_broker.subscribe(district_code)
        heartbeat_interval = max(5.0, float(settings.sse_heartbeat_seconds))
        poll_interval = min(2.5, heartbeat_interval)
        last_heartbeat = asyncio.get_running_loop().time()

        try:
            while True:
                if await request.is_disconnected():
                    break
                try:
                    await asyncio.wait_for(queue.get(), timeout=poll_interval)
                except TimeoutError:
                    pass

                # Open a short-lived DB session so idle SSE clients never pin pool connections
                async with get_session_factory()() as poll_session:
                    new_rows = (
                        await poll_session.execute(
                            select(DomainOutboxEvent)
                            .where(DomainOutboxEvent.district_code == district_code)
                            .where(DomainOutboxEvent.sequence_no > cursor)
                            .order_by(DomainOutboxEvent.sequence_no.asc())
                            .limit(100)
                        )
                    ).scalars().all()

                for row in new_rows:
                    env = to_event_envelope(row).model_dump(mode="json")
                    cursor = max(cursor, row.sequence_no)
                    yield _format_sse_frame(
                        event_name=row.event_type,
                        data=env,
                        event_id=row.sequence_no,
                    )

                now_mono = asyncio.get_running_loop().time()
                if now_mono - last_heartbeat >= heartbeat_interval:
                    last_heartbeat = now_mono
                    yield f": heartbeat {datetime.now(UTC).isoformat()}\n\n"
        finally:
            operational_broker.unsubscribe(district_code, queue)

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/districts/{district_code}/recent", response_model=RecentEventsResponse)
async def list_recent_operational_events(
    district_code: str,
    after_sequence_no: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=200),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> RecentEventsResponse:
    await _ensure_district(session, district_code)
    assert_district_scope(actor, district_code)

    rows = (
        await session.execute(
            select(DomainOutboxEvent)
            .where(DomainOutboxEvent.district_code == district_code)
            .where(DomainOutboxEvent.sequence_no > after_sequence_no)
            .order_by(DomainOutboxEvent.sequence_no.asc())
            .limit(limit)
        )
    ).scalars().all()
    latest_seq = (
        await session.execute(
            select(func.coalesce(func.max(DomainOutboxEvent.sequence_no), 0)).where(
                DomainOutboxEvent.district_code == district_code
            )
        )
    ).scalar_one()

    return RecentEventsResponse(
        district_code=district_code,
        after_sequence_no=after_sequence_no,
        latest_sequence_no=int(latest_seq),
        server_time=datetime.now(UTC),
        items=[to_event_envelope(r) for r in rows],
    )


@router.get("/districts/{district_code}/outbox", response_model=OutboxListResponse)
async def list_district_outbox_events(
    district_code: str,
    status_filter: OutboxStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    actor: User = Depends(require_roles(UserRole.COMMANDER, UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> OutboxListResponse:
    await _ensure_district(session, district_code)
    assert_district_scope(actor, district_code)

    counts = await get_outbox_status_counts(session, district_code=district_code)
    stmt = (
        select(DomainOutboxEvent)
        .where(DomainOutboxEvent.district_code == district_code)
        .order_by(desc(DomainOutboxEvent.sequence_no))
        .limit(limit)
    )
    if status_filter is not None:
        stmt = stmt.where(DomainOutboxEvent.status == status_filter.value)
    rows = (await session.execute(stmt)).scalars().all()
    return OutboxListResponse(
        district_code=district_code,
        counts=counts,
        items=[to_outbox_item(r) for r in rows],
    )


@router.post("/districts/{district_code}/outbox/publish", response_model=OutboxPublishResult)
async def trigger_outbox_publish(
    district_code: str,
    batch_size: int = Query(default=50, ge=1, le=200),
    actor: User = Depends(require_roles(UserRole.COMMANDER, UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> OutboxPublishResult:
    await _ensure_district(session, district_code)
    assert_district_scope(actor, district_code)
    return await publish_pending_outbox_events(
        session,
        district_code=district_code,
        batch_size=batch_size,
    )


@router.post("/districts/{district_code}/outbox/replay", response_model=OutboxReplayResponse)
async def trigger_outbox_replay(
    district_code: str,
    body: OutboxReplayRequest,
    actor: User = Depends(require_roles(UserRole.COMMANDER, UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> OutboxReplayResponse:
    await _ensure_district(session, district_code)
    assert_district_scope(actor, district_code)
    return await replay_outbox_events(
        session,
        district_code=district_code,
        actor=actor,
        event_ids=body.event_ids,
        reason=body.reason,
    )
