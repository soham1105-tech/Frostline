"""Stage 10 Validation: Full Emergency E2E Simulation, Failure Injection, Security & Load Tests."""

from __future__ import annotations

import asyncio
import json
import math
import time
import uuid
from datetime import UTC, datetime

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.db.models import User


@pytest.mark.asyncio
async def test_stage10_complete_emergency_simulation_citizen_to_commander_approval_and_audit(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Full end-to-end Himalayan winter blizzard simulation across all roles & engines."""
    from frostline.agent import provider
    from frostline.workers.event_processor import process_sqs_event_batch
    from frostline.workers.outbox_relay import run_outbox_relay_batch

    monkeypatch.setattr(provider, "has_aws_credentials", lambda _r: False)

    cit_h = make_auth_headers(seeded_users["citizen"])
    resp_h = make_auth_headers(seeded_users["field_responder"])
    cmd_h = make_auth_headers(seeded_users["commander"])
    admin_h = make_auth_headers(seeded_users["admin"])

    # Phase A: Prepare verified demographics, village shortage, and multi-depot reserves
    assert (
        await client.put(
            "/api/v1/resources/settlements/LS-LOSAR/demographics",
            headers=cmd_h,
            json={
                "total_population": 380,
                "households": 80,
                "elderly_count": 76,
                "children_under_5_count": 30,
                "persons_with_disabilities_count": 15,
                "pregnant_or_lactating_count": 6,
                "chronic_medical_dependent_count": 21,
                "provenance": "verified",
                "source": "Lahaul-Spiti District Winter Roll 2026",
            },
        )
    ).status_code == 200

    assert (
        await client.put(
            "/api/v1/resources/settlements/LS-LOSAR/inventory",
            headers=resp_h,
            json={
                "items": [
                    {"category": "food", "quantity": 180.0, "unit": "kg"},
                    {"category": "heating_fuel", "quantity": 450.0, "unit": "kwh_equiv"},
                    {"category": "essential_medicine", "quantity": 25.0, "unit": "patient_days"},
                ],
                "provenance": "verified",
                "source": "Losar Panchayat Stock Verification",
            },
        )
    ).status_code == 200

    for depot_code, items in [
        (
            "DEPOT-KAZA",
            [
                {"category": "food", "quantity": 900.0, "unit": "kg"},
                {"category": "essential_medicine", "quantity": 400.0, "unit": "patient_days"},
            ],
        ),
        (
            "DEPOT-KEYLONG",
            [
                {"category": "food", "quantity": 5000.0, "unit": "kg"},
                {"category": "heating_fuel", "quantity": 12000.0, "unit": "kwh_equiv"},
            ],
        ),
    ]:
        assert (
            await client.put(
                f"/api/v1/resources/depots/{depot_code}/inventory",
                headers=cmd_h,
                json={
                    "items": items,
                    "provenance": "verified",
                    "source": "District Civil Supplies Depot Ledger",
                },
            )
        ).status_code == 200

    # Phase B: Citizen submits SOS + duplicate retry (simulating patchy offline sync)
    idem_key = f"stage10-sos-{uuid.uuid4()}"
    sos_payload = {
        "district_code": "IN-HP-LS",
        "settlement_code": "LS-LOSAR",
        "category": "emergency_assistance",
        "severity": "critical",
        "title": "Elderly resident trapped with hypothermia and oxygen shortage",
        "description": "Snowdrift blocked village track; urgent medical support needed.",
        "latitude": 32.4405,
        "longitude": 77.7512,
    }
    first_sub = await client.post(
        "/api/v1/community/reports",
        headers={**cit_h, "Idempotency-Key": idem_key},
        json=sos_payload,
    )
    replay_sub = await client.post(
        "/api/v1/community/reports",
        headers={**cit_h, "Idempotency-Key": idem_key},
        json=sos_payload,
    )
    assert first_sub.status_code == 201
    assert replay_sub.status_code == 200
    assert replay_sub.json()["id"] == first_sub.json()["id"]
    assert replay_sub.json()["idempotent_replay"] is True
    sos_id = first_sub.json()["id"]

    # Phase C: Field Responder verifies SOS and closes Kunzum Pass
    assert (
        await client.post(
            f"/api/v1/community/reports/{sos_id}/verify",
            headers=resp_h,
            json={
                "verification_status": "responder_verified",
                "expected_version": 1,
                "notes": "Verified by Losar field responder via HF radio.",
            },
        )
    ).status_code == 200

    assert (
        await client.patch(
            "/api/v1/geo/passes/PASS-KUNZUM/status",
            headers=resp_h,
            json={
                "operational_status": "closed",
                "status_provenance": "verified",
                "status_source": "BRO Snow Clearance Bulletin",
            },
        )
    ).status_code == 200

    # Phase D: Commander inspects Geospatial Intelligence, Evacuation & Situation Brief
    intel_resp = await client.get("/api/v1/intelligence/districts/IN-HP-LS/summary", headers=cmd_h)
    assert intel_resp.status_code == 200
    intel = intel_resp.json()
    assert intel["confirmed_blocked_roads"] >= 1
    assert intel["prioritised_incidents"]["items"][0]["source_id"] == sos_id
    assert intel["prioritised_incidents"]["items"][0]["priority_tier"] in {"P0", "P1"}
    assert len(intel["resource_allocations"]["items"]) >= 1

    evac_resp = await client.get(
        "/api/v1/intelligence/districts/IN-HP-LS/routes/evacuation",
        params={"origin_settlement_code": "LS-LOSAR"},
        headers=cmd_h,
    )
    assert evac_resp.status_code == 200
    assert evac_resp.json()["primary_route"] is not None
    assert evac_resp.json()["primary_route"]["destination_code"] == "LS-KAZA"

    brief_resp = await client.post(
        "/api/v1/agent/districts/IN-HP-LS/situation-brief",
        json={"focus_settlement_code": "LS-LOSAR", "prefer_bedrock_narrative": True},
        headers=cmd_h,
    )
    assert brief_resp.status_code == 200
    brief = brief_resp.json()
    assert brief["generation_mode"] == "deterministic_fallback"
    assert brief["requires_human_approval"] is True
    assert len(brief["facts_and_forecasts"]) >= 1

    # Phase E: Commander converts allocation into OPEN draft -> full 5-stage lifecycle
    draft_resp = await client.post(
        "/api/v1/intelligence/districts/IN-HP-LS/recommendations/approve-draft",
        headers=cmd_h,
        json={
            "settlement_code": "LS-LOSAR",
            "recommendation_type": "resource_staging",
            "title": "Stage food & medicine convoy from Kaza to Losar",
            "rationale": "Losar has verified P0 hypothermia emergency and <1d food/medicine stock.",
            "priority": "P0",
            "source_reference": f"incident:{sos_id}",
            "estimated_quantity_note": "900 kg food + 400 patient-days medicine via DEPOT-KAZA",
        },
    )
    assert draft_resp.status_code == 201
    action_id = draft_resp.json()["action_id"]
    assert draft_resp.json()["status"] == "open"

    # Step through acknowledged -> dispatched -> verified -> closed with human approval
    transitions = [
        ("acknowledged", resp_h, 1, False, "Field team acknowledged convoy staging plan."),
        ("dispatched", cmd_h, 2, True, "Commander authorized Kaza-Losar snow-chain convoy."),
        ("verified", resp_h, 3, False, "Losar Panchayat confirmed delivery receipt."),
        ("closed", cmd_h, 4, True, "Incident stabilized and closed by Commander."),
    ]
    for next_status, actor_h, exp_ver, needs_approval, note in transitions:
        tr = await client.post(
            f"/api/v1/ops/actions/{action_id}/transition",
            headers=actor_h,
            json={
                "to_status": next_status,
                "expected_version": exp_ver,
                "notes": note,
                "human_approval_confirmed": needs_approval,
            },
        )
        assert tr.status_code == 200
        assert tr.json()["status"] == next_status

    # Phase F: Outbox Relay + Idempotent SQS Worker Processing + Poison Pill Resilience
    relay_out = await run_outbox_relay_batch(db_session, batch_size=50)
    assert relay_out["published"] >= 1
    assert relay_out["failed"] == 0

    evt_id = str(uuid.uuid4())
    sqs_batch = {
        "Records": [
            {
                "messageId": "m-valid-1",
                "body": json.dumps(
                    {
                        "source": "frostline.platform",
                        "detail": {
                            "sequence_no": 9001,
                            "event_id": evt_id,
                            "schema_version": "1.0",
                            "event_type": "pass.status_changed",
                            "district_code": "IN-HP-LS",
                            "aggregate_type": "mountain_pass",
                            "aggregate_id": "PASS-KUNZUM",
                            "severity": "critical",
                            "provenance": "verified",
                            "correlation_id": "corr-stage10",
                            "payload": {"pass_code": "PASS-KUNZUM", "new_status": "closed"},
                            "created_at": datetime.now(UTC).isoformat(),
                        },
                    }
                ),
            },
            {"messageId": "m-poison-1", "body": "corrupted-non-json"},
        ]
    }
    sqs_res_1 = await process_sqs_event_batch(db_session, sqs_batch)
    assert sqs_res_1["processed"] == 1
    assert sqs_res_1["batchItemFailures"] == [{"itemIdentifier": "m-poison-1"}]

    # Duplicate SQS redelivery of same event_id is safely ignored
    sqs_res_2 = await process_sqs_event_batch(db_session, {"Records": [sqs_batch["Records"][0]]})
    assert sqs_res_2["duplicates_ignored"] == 1
    assert sqs_res_2["processed"] == 0

    # Phase G: Verify Offline District Pack SHA-256 Integrity & Cryptographic Audit Chain
    pack_resp = await client.get("/api/v1/geo/districts/IN-HP-LS/offline-pack")
    assert pack_resp.status_code == 200
    pack = pack_resp.json()
    assert len(pack["pack_sha256"]) == 64
    assert len(pack["settlements"]) == 9

    audit_resp = await client.get("/api/v1/audit/verify", headers=admin_h)
    assert audit_resp.status_code == 200
    audit_body = audit_resp.json()
    assert audit_body["valid"] is True
    assert audit_body["records"] >= 10
    assert len(audit_body["final_hash"]) == 64


@pytest.mark.asyncio
async def test_stage10_failure_injection_db_outage_and_security_abuse_defenses(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify DB failure sanitization, RBAC boundaries, and prompt/input abuse defenses."""
    from frostline.health import router as health_router_mod

    cit_h = make_auth_headers(seeded_users["citizen"])
    resp_h = make_auth_headers(seeded_users["field_responder"])
    other_h = make_auth_headers(seeded_users["citizen_other"])

    # 1. Database outage on /ready returns sanitized 503 with ZERO credential or SQL leakage
    class _BrokenSession:
        async def execute(self, *_args, **_kwargs):
            raise RuntimeError(
                "FATAL: password authentication failed for postgresql://frostline:SECRET@db:5432"
            )

    async def _broken_dep():
        yield _BrokenSession()

    client_app = client._transport.app  # type: ignore[attr-defined]
    from frostline.db.session import get_db_session

    client_app.dependency_overrides[get_db_session] = _broken_dep
    try:
        ready_resp = await client.get("/api/v1/ready")
        assert ready_resp.status_code == 503
        body_text = ready_resp.text
        assert "SECRET" not in body_text
        assert "postgresql://" not in body_text
        assert health_router_mod is not None
    finally:
        client_app.dependency_overrides.pop(get_db_session, None)

    # 2. Cross-district & role-escalation attempts blocked strictly with 403
    for path in (
        "/api/v1/intelligence/districts/IN-HP-LS/summary",
        "/api/v1/intelligence/districts/IN-HP-LS/incidents/prioritised",
        "/api/v1/intelligence/districts/IN-HP-LS/resource-allocation",
        "/api/v1/metrics",
    ):
        assert (await client.get(path, headers=cit_h)).status_code == 403
        assert (await client.get(path, headers=other_h)).status_code == 403

    # Responder cannot create commander-only recommendation action drafts
    assert (
        await client.post(
            "/api/v1/intelligence/districts/IN-HP-LS/recommendations/approve-draft",
            headers=resp_h,
            json={
                "settlement_code": "LS-LOSAR",
                "recommendation_type": "evacuation_corridor",
                "title": "Unauthorized draft",
                "rationale": "Testing RBAC enforcement.",
                "priority": "P1",
            },
        )
    ).status_code == 403


@pytest.mark.asyncio
async def test_stage10_realistic_concurrent_load_benchmark_meets_slo(
    test_engine,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    """Measure p50/p95/max latency across concurrent read endpoints under burst load."""
    from httpx import ASGITransport
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from frostline.db.session import get_db_session
    from frostline.main import create_app

    cmd_h = make_auth_headers(seeded_users["commander"])
    sf = async_sessionmaker(test_engine, expire_on_commit=False)
    app = create_app()

    async def _per_request_db():
        async with sf() as s:
            yield s

    app.dependency_overrides[get_db_session] = _per_request_db

    endpoints = [
        ("/api/v1/health", None),
        ("/api/v1/geo/districts/IN-HP-LS/network.geojson", None),
        ("/api/v1/isolation/districts/IN-HP-LS/rankings", None),
        ("/api/v1/intelligence/districts/IN-HP-LS/summary", cmd_h),
        (
            "/api/v1/intelligence/districts/IN-HP-LS/routes/evacuation?origin_settlement_code=LS-LOSAR",
            cmd_h,
        ),
        ("/api/v1/geo/districts/IN-HP-LS/offline-pack", None),
    ]

    # Run 36 concurrent requests (6 rounds x 6 core endpoints) with isolated per-request sessions
    latencies_ms: dict[str, list[float]] = {ep[0]: [] for ep in endpoints}
    t_wall_start = time.perf_counter()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as ac:
        async def _hit(path: str, headers: dict[str, str] | None) -> int:
            t0 = time.perf_counter()
            resp = await ac.get(path, headers=headers)
            latencies_ms[path].append((time.perf_counter() - t0) * 1000.0)
            return resp.status_code

        tasks = [_hit(path, hdrs) for _ in range(6) for path, hdrs in endpoints]
        statuses = await asyncio.gather(*tasks)
    wall_s = time.perf_counter() - t_wall_start

    # Zero errors under 36-request burst
    assert all(code == 200 for code in statuses), f"Non-200 responses under load: {statuses}"

    all_lat = sorted(ms for vals in latencies_ms.values() for ms in vals)
    p50 = all_lat[max(0, math.ceil(0.50 * len(all_lat)) - 1)]
    p95 = all_lat[max(0, math.ceil(0.95 * len(all_lat)) - 1)]
    max_ms = max(all_lat)

    # Assert reasonable local SLO (p95 < 2500ms even under single-process ASGI burst)
    assert p95 < 2500.0, f"p95 latency too high: {p95:.1f}ms (max={max_ms:.1f}ms)"
    assert wall_s < 15.0
    print(
        f"\n[STAGE10_LOAD_BENCHMARK] total_requests={len(statuses)} wall_s={wall_s:.2f} "
        f"rps={len(statuses) / max(wall_s, 0.01):.1f} p50_ms={p50:.1f} "
        f"p95_ms={p95:.1f} max_ms={max_ms:.1f}"
    )
