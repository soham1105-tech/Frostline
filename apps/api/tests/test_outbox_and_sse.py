"""TDD tests for Stage 1: Transactional Outbox, Idempotent Consumers & Operational SSE."""

from __future__ import annotations

import asyncio
import io
import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.db.models import User
from frostline.main import create_app


def _make_jpeg() -> bytes:
    img = Image.new("RGB", (180, 120), color=(215, 222, 230))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, 160, 100], fill=(70, 82, 95))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def _parse_sse_events(raw_body: str) -> list[dict[str, str]]:
    """Parse standard SSE frames (ignoring comment lines starting with ':')."""
    events: list[dict[str, str]] = []
    current: dict[str, str] = {}
    for line in raw_body.splitlines():
        if line.startswith(":"):
            continue
        if not line.strip():
            if current:
                events.append(current)
                current = {}
            continue
        if ":" in line:
            field, val = line.split(":", 1)
            val = val.lstrip(" ")
            if field == "data" and "data" in current:
                current["data"] += "\n" + val
            else:
                current[field] = val
    if current:
        events.append(current)
    return events


@pytest.mark.asyncio
async def test_domain_mutations_persist_transactional_outbox_events_with_correlation(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    from frostline.events.models import DomainOutboxEvent

    cit_headers = make_auth_headers(seeded_users["citizen"])
    cmd_headers = make_auth_headers(seeded_users["commander"])
    req_corr_id = f"corr-{uuid.uuid4().hex[:16]}"

    # 1. Citizen report submission emits emergency.report_submitted in same transaction
    r_rep = await client.post(
        "/api/v1/community/reports",
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "category": "blocked_road",
            "severity": "critical",
            "title": "Avalanche drift across Kunzum approach",
            "description": "Road completely impassable near Losar checkpost.",
            "latitude": 32.4375,
            "longitude": 77.7506,
        },
        headers={
            **cit_headers,
            "Idempotency-Key": str(uuid.uuid4()),
            "X-Request-ID": req_corr_id,
        },
    )
    assert r_rep.status_code == 201
    report_id = r_rep.json()["id"]

    # 2. Commander updates pass status -> emits pass.status_changed
    r_pass = await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "BRO field bulletin",
        },
        headers=cmd_headers,
    )
    assert r_pass.status_code == 200

    # 3. Commander evaluates alerts & opens operational action
    r_alert = await client.post(
        "/api/v1/ops/districts/IN-HP-LS/alerts/evaluate",
        headers=cmd_headers,
    )
    assert r_alert.status_code == 200

    rows = (
        await db_session.execute(
            select(DomainOutboxEvent).order_by(DomainOutboxEvent.sequence_no.asc())
        )
    ).scalars().all()
    types = [r.event_type for r in rows]
    assert "emergency.report_submitted" in types
    assert "pass.status_changed" in types
    assert "operations.alert_evaluated" in types

    report_evt = next(r for r in rows if r.event_type == "emergency.report_submitted")
    assert report_evt.schema_version == "1.0"
    assert report_evt.district_code == "IN-HP-LS"
    assert report_evt.aggregate_id == report_id
    assert report_evt.correlation_id == req_corr_id
    assert report_evt.status == "pending"
    assert report_evt.provenance == "estimated"


@pytest.mark.asyncio
async def test_outbox_publish_retry_dlq_replay_and_idempotent_consumer(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    from frostline.events.models import DomainOutboxEvent, OutboxStatus
    from frostline.events.publisher import (
        consume_event_idempotently,
        enqueue_domain_event,
        publish_pending_outbox_events,
    )

    # Enqueue an event transactionally with max_attempts=2
    evt = await enqueue_domain_event(
        db_session,
        event_type="road.status_changed",
        district_code="IN-HP-LS",
        aggregate_type="road_segment",
        aggregate_id="SEG-LOSAR-KAZA",
        severity="high",
        provenance="verified",
        correlation_id="corr-dlq-test-01",
        payload={"previous_status": "open", "new_status": "closed"},
        max_attempts=2,
    )
    await db_session.commit()

    class _FailingPublisher:
        async def publish(self, event: DomainOutboxEvent) -> None:
            raise RuntimeError("EventBridge throttled")

    # Attempt 1 -> status=failed, next_attempt_at pushed into future
    res1 = await publish_pending_outbox_events(db_session, publisher=_FailingPublisher())
    assert res1.failed == 1
    assert res1.dead_lettered == 0
    await db_session.refresh(evt)
    assert evt.status == OutboxStatus.FAILED.value
    assert evt.attempt_count == 1
    assert "EventBridge throttled" in (evt.last_error or "")

    # Make it immediately due again -> Attempt 2 exhausts max_attempts -> dead_letter
    evt.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    await db_session.commit()

    res2 = await publish_pending_outbox_events(db_session, publisher=_FailingPublisher())
    assert res2.dead_lettered == 1
    await db_session.refresh(evt)
    assert evt.status == OutboxStatus.DEAD_LETTER.value
    assert evt.attempt_count == 2

    # Commander replays dead-letter event via API
    cmd_headers = make_auth_headers(seeded_users["commander"])
    r_replay = await client.post(
        "/api/v1/events/districts/IN-HP-LS/outbox/replay",
        json={"event_ids": [str(evt.event_id)], "reason": "EventBridge recovered"},
        headers=cmd_headers,
    )
    assert r_replay.status_code == 200
    assert r_replay.json()["replayed_count"] == 1

    # Now publish succeeds via Commander publish endpoint
    r_pub = await client.post(
        "/api/v1/events/districts/IN-HP-LS/outbox/publish",
        headers=cmd_headers,
    )
    assert r_pub.status_code == 200
    assert r_pub.json()["published"] >= 1
    await db_session.refresh(evt)
    assert evt.status == OutboxStatus.PUBLISHED.value
    assert evt.published_at is not None

    # Idempotent consumer executes exactly once even when redelivered twice
    calls = 0

    async def _handler(_session: AsyncSession, _e: DomainOutboxEvent) -> dict[str, int]:
        nonlocal calls
        calls += 1
        return {"reassessed": 1}

    first = await consume_event_idempotently(
        db_session, consumer_name="risk-reassessment-worker", event=evt, handler=_handler
    )
    second = await consume_event_idempotently(
        db_session, consumer_name="risk-reassessment-worker", event=evt, handler=_handler
    )
    # Distinct consumer processes independently
    other = await consume_event_idempotently(
        db_session, consumer_name="sns-notifier-worker", event=evt, handler=_handler
    )

    assert first.duplicate_ignored is False
    assert second.duplicate_ignored is True
    assert other.duplicate_ignored is False
    assert calls == 2


@pytest.mark.asyncio
async def test_concurrent_idempotent_submissions_never_500_for_community_and_visual(
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    """Regression test: two simultaneous uploads with identical Idempotency-Key return 201 + 200."""
    # Use real DB connections (separate sessions per request, no shared test db_session override)
    app = create_app()
    cit_headers = make_auth_headers(seeded_users["citizen"])
    comm_key = str(uuid.uuid4())
    vis_key = str(uuid.uuid4())
    jpeg = _make_jpeg()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        comm_payload = {
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-KEYLONG",
            "category": "fuel_shortage",
            "severity": "high",
            "title": "Heating fuel running low in Keylong ward 3",
            "description": "Concurrent offline sync retry test.",
            "latitude": 32.5708,
            "longitude": 77.0317,
        }
        r_comm_a, r_comm_b = await asyncio.gather(
            c.post(
                "/api/v1/community/reports",
                json=comm_payload,
                headers={**cit_headers, "Idempotency-Key": comm_key},
            ),
            c.post(
                "/api/v1/community/reports",
                json=comm_payload,
                headers={**cit_headers, "Idempotency-Key": comm_key},
            ),
        )
        comm_statuses = sorted([r_comm_a.status_code, r_comm_b.status_code])
        assert comm_statuses == [200, 201], (r_comm_a.text, r_comm_b.text)
        assert r_comm_a.json()["id"] == r_comm_b.json()["id"]

        async def _post_visual():
            return await c.post(
                "/api/v1/visual/reports",
                headers={**cit_headers, "Idempotency-Key": vis_key},
                data={
                    "district_code": "IN-HP-LS",
                    "settlement_code": "LS-KEYLONG",
                    "latitude": "32.5708",
                    "longitude": "77.0317",
                    "gps_accuracy_m": "12.0",
                    "gps_permission_granted": "true",
                    "citizen_category": "snow_blocked_road",
                    "citizen_description": "Concurrent visual retry test",
                },
                files={"image": ("hazard.jpg", jpeg, "image/jpeg")},
            )

        r_vis_a, r_vis_b = await asyncio.gather(_post_visual(), _post_visual())
        vis_statuses = sorted([r_vis_a.status_code, r_vis_b.status_code])
        assert vis_statuses == [200, 201], (r_vis_a.text, r_vis_b.text)
        assert r_vis_a.json()["id"] == r_vis_b.json()["id"]


@pytest.mark.asyncio
async def test_operational_sse_rbac_district_isolation_and_missed_event_replay(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    from frostline.core.security import hash_password
    from frostline.db.models import UserRole

    other_cmd = User(
        email="chamoli.commander@frostline.example",
        full_name="Chamoli Commander",
        password_hash=hash_password("StrongPass!123"),
        role=UserRole.COMMANDER,
        district_code="IN-UK-CH",
    )
    db_session.add(other_cmd)
    await db_session.commit()
    await db_session.refresh(other_cmd)

    cit_headers = make_auth_headers(seeded_users["citizen"])
    resp_headers = make_auth_headers(seeded_users["field_responder"])
    cmd_headers = make_auth_headers(seeded_users["commander"])
    other_cmd_headers = make_auth_headers(other_cmd)

    # RBAC: citizen blocked (403); cross-district commander blocked (403)
    assert (
        await client.get(
            "/api/v1/events/districts/IN-HP-LS/stream?once=true", headers=cit_headers
        )
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/events/districts/IN-HP-LS/stream?once=true", headers=other_cmd_headers
        )
    ).status_code == 403
    assert (
        await client.get("/api/v1/events/districts/IN-HP-LS/outbox", headers=resp_headers)
    ).status_code == 403

    # Generate 2 distinct operational events in IN-HP-LS
    r1 = await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "BRO snow clearance",
        },
        headers=cmd_headers,
    )
    assert r1.status_code == 200

    r2 = await client.patch(
        "/api/v1/geo/roads/SEG-LOSAR-KAZA/status",
        json={
            "operational_status": "restricted",
            "status_provenance": "verified",
            "status_source": "Field patrol",
        },
        headers=resp_headers,
    )
    assert r2.status_code == 200

    # 1. Initial SSE catch-up delivers both events with monotonic sequence IDs
    stream1 = await client.get(
        "/api/v1/events/districts/IN-HP-LS/stream?once=true",
        headers=resp_headers,
    )
    assert stream1.status_code == 200
    assert stream1.headers["content-type"].startswith("text/event-stream")
    frames1 = _parse_sse_events(stream1.text)
    event_frames1 = [f for f in frames1 if f.get("event") != "connected"]
    assert len(event_frames1) >= 2
    first_seq = int(event_frames1[0]["id"])
    second_seq = int(event_frames1[1]["id"])
    assert second_seq > first_seq

    first_payload = json.loads(event_frames1[0]["data"])
    assert first_payload["schema_version"] == "1.0"
    assert first_payload["district_code"] == "IN-HP-LS"

    # 2. Reconnect with Last-Event-ID = first_seq -> replays ONLY missed events (> first_seq)
    stream2 = await client.get(
        "/api/v1/events/districts/IN-HP-LS/stream?once=true",
        headers={**cmd_headers, "Last-Event-ID": str(first_seq)},
    )
    assert stream2.status_code == 200
    frames2 = _parse_sse_events(stream2.text)
    event_frames2 = [f for f in frames2 if f.get("event") != "connected"]
    replayed_ids = [int(f["id"]) for f in event_frames2]
    assert first_seq not in replayed_ids
    assert second_seq in replayed_ids

    # 3. REST catch-up endpoint matches cursor semantics
    recent = await client.get(
        f"/api/v1/events/districts/IN-HP-LS/recent?after_sequence_no={first_seq}",
        headers=cmd_headers,
    )
    assert recent.status_code == 200
    recent_body = recent.json()
    assert recent_body["district_code"] == "IN-HP-LS"
    assert [item["sequence_no"] for item in recent_body["items"]] == replayed_ids


@pytest.mark.asyncio
async def test_citizen_safe_sse_stream_delivers_road_updates_without_internal_actions(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    cit_headers = make_auth_headers(seeded_users["citizen"])
    cmd_headers = make_auth_headers(seeded_users["commander"])

    # Trigger both a citizen-safe event (pass update) and an internal-only event (action creation)
    r_pass = await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "Field check",
        },
        headers=cmd_headers,
    )
    assert r_pass.status_code == 200

    r_act = await client.post(
        "/api/v1/ops/actions",
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "action_type": "supply_dispatch",
            "title": "Internal convoy staging secret note",
            "description": "Private operational staging detail.",
        },
        headers=cmd_headers,
    )
    assert r_act.status_code == 201

    # Citizen in district receives sanitized pass update, never internal operational actions
    res = await client.get(
        "/api/v1/events/districts/IN-HP-LS/citizen-stream?once=true",
        headers=cit_headers,
    )
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    frames = _parse_sse_events(res.text)
    event_names = [f.get("event") for f in frames if f.get("event") != "connected"]
    assert "pass.status_changed" in event_names
    assert not any((name or "").startswith("operations.action") for name in event_names)
    assert "Internal convoy staging secret note" not in res.text

    # Cross-district access is still blocked (403)
    denied = await client.get(
        "/api/v1/events/districts/IN-UK-CH/citizen-stream?once=true",
        headers=cit_headers,
    )
    assert denied.status_code == 403
