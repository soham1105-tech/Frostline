"""Phase 7: Security hardening, observability, resilience, and full cross-role E2E tests."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.agent.tools import FrostlineToolContext
from frostline.core.config import _DEV_JWT_PLACEHOLDER, Settings, get_settings
from frostline.core.errors import AppError
from frostline.core.rate_limit import rate_limiter
from frostline.weather import open_meteo
from frostline.weather.models import WeatherSnapshot
from frostline.weather.service import sync_district_weather


@pytest.mark.asyncio
async def test_security_headers_and_request_id_on_responses(
    client: AsyncClient,
    seeded_users,
) -> None:
    res = await client.get("/api/v1/health", headers={"X-Request-ID": "req-phase7-audit-001"})
    assert res.status_code == 200
    assert res.headers["x-request-id"] == "req-phase7-audit-001"
    assert res.headers["x-content-type-options"] == "nosniff"
    assert res.headers["x-frame-options"] == "DENY"
    assert res.headers["referrer-policy"] == "strict-origin-when-cross-origin"
    assert "geolocation=(self)" in res.headers["permissions-policy"]

    # Auth endpoints must enforce Cache-Control: no-store
    login_res = await client.post(
        "/api/v1/auth/login",
        json={"email": seeded_users["citizen"].email, "password": "StrongPass!123"},
    )
    assert login_res.status_code == 200
    assert login_res.headers.get("cache-control") == "no-store"


def test_production_config_rejects_dev_secrets_and_wildcard_cors() -> None:
    strong_secret = "x" * 48
    with pytest.raises(ValidationError, match="unique JWT_SECRET_KEY"):
        Settings(
            FROSTLINE_ENV="production",
            JWT_SECRET_KEY=_DEV_JWT_PLACEHOLDER,
            DATABASE_URL="postgresql+asyncpg://u:real_prod_pw@rds.ap-south-1.amazonaws.com:5432/frostline",
            CORS_ORIGINS="https://frostline.in",
        )

    with pytest.raises(ValidationError, match="default dev DB password"):
        Settings(
            FROSTLINE_ENV="production",
            JWT_SECRET_KEY=strong_secret,
            DATABASE_URL="postgresql+asyncpg://frostline:frostline_dev_change_me@rds:5432/frostline",
            CORS_ORIGINS="https://frostline.in",
        )

    with pytest.raises(ValidationError, match="Wildcard CORS"):
        Settings(
            FROSTLINE_ENV="production",
            JWT_SECRET_KEY=strong_secret,
            DATABASE_URL="postgresql+asyncpg://u:real_prod_pw@rds.ap-south-1.amazonaws.com:5432/frostline",
            CORS_ORIGINS="*",
        )

    valid_prod = Settings(
        FROSTLINE_ENV="production",
        JWT_SECRET_KEY=strong_secret,
        DATABASE_URL="postgresql+asyncpg://u:real_prod_pw@rds.ap-south-1.amazonaws.com:5432/frostline",
        CORS_ORIGINS="https://frostline.in",
        FROSTLINE_MEDIA_STORAGE_BACKEND="s3",
        FROSTLINE_MEDIA_S3_BUCKET="frostline-evidence-prod",
        FROSTLINE_MEDIA_S3_KMS_KEY_ID="arn:aws:kms:ap-south-1:123456789012:key/prod-cmk",
        FROSTLINE_SCHEDULER_MODE="external",
    )
    assert valid_prod.frostline_env == "production"


@pytest.mark.asyncio
async def test_auth_login_rate_limiting_blocks_brute_force(
    client: AsyncClient,
    seeded_users,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    rate_limiter.reset()
    monkeypatch.setenv("FROSTLINE_AUTH_RATE_LIMIT_PER_MIN", "3")
    get_settings.cache_clear()
    try:
        for _ in range(3):
            res = await client.post(
                "/api/v1/auth/login",
                json={"email": seeded_users["citizen"].email, "password": "WrongPassword!999"},
            )
            assert res.status_code == 401

        blocked = await client.post(
            "/api/v1/auth/login",
            json={"email": seeded_users["citizen"].email, "password": "StrongPass!123"},
        )
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "rate_limit_exceeded"
    finally:
        get_settings.cache_clear()
        rate_limiter.reset()


@pytest.mark.asyncio
async def test_operational_metrics_rbac_and_structure(
    client: AsyncClient,
    seeded_users,
    make_auth_headers,
) -> None:
    cit = await client.get("/api/v1/metrics", headers=make_auth_headers(seeded_users["citizen"]))
    assert cit.status_code == 403

    resp = await client.get(
        "/api/v1/metrics", headers=make_auth_headers(seeded_users["field_responder"])
    )
    assert resp.status_code == 403

    cmd = await client.get("/api/v1/metrics", headers=make_auth_headers(seeded_users["commander"]))
    assert cmd.status_code == 200
    body = cmd.json()
    assert body["service"] == "frostline-api"
    assert body["http"]["requests_total"] >= 1
    assert "weather_scheduler" in body
    assert "db_pool" in body


@pytest.mark.asyncio
async def test_ai_tool_boundary_blocks_cross_district_prompt_escalation(
    db_session: AsyncSession,
    seeded_users,
) -> None:
    # A commander scoped to IN-HP-LS must NEVER access Chamoli (IN-UK-CH) via AI tools.
    tool_ctx = FrostlineToolContext(
        session=db_session,
        actor=seeded_users["commander"],
        district_code="IN-HP-LS",
    )
    with pytest.raises(AppError) as exc_info:
        await tool_ctx.rank_villages("IN-UK-CH")
    assert exc_info.value.status_code == 403


@pytest.mark.asyncio
async def test_resilience_open_meteo_outage_and_stale_weather_handling(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users,
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Simulate an Open-Meteo upstream outage — must fail honestly without fabricating data.
    async def _outage(*args, **kwargs):
        raise httpx.ConnectTimeout("Open-Meteo upstream timeout")

    monkeypatch.setattr(open_meteo, "fetch_open_meteo_forecast", _outage)
    summary = await sync_district_weather(db_session, district_code="IN-HP-LS")
    assert summary.synced_count == 0
    assert summary.failed_count == 9

    # Insert a 4-hour-old snapshot for Losar and verify stale classification.
    stale_time = datetime.now(UTC) - timedelta(hours=4)
    db_session.add(
        WeatherSnapshot(
            settlement_code="LS-LOSAR",
            district_code="IN-HP-LS",
            provenance="live",
            observation_type="model_forecast",
            provider="open-meteo",
            forecast_horizon_hours=72,
            dem_elevation_m=4090.0,
            temperature_c=-14.5,
            apparent_temperature_c=-21.0,
            wind_speed_kmh=24.0,
            wind_gusts_kmh=48.0,
            snowfall_cm=6.0,
            next_24h_snowfall_cm=18.0,
            next_24h_min_temp_c=-19.0,
            next_72h_snowfall_cm=32.0,
            freezing_level_m=2400.0,
            valid_at=stale_time,
            fetched_at=stale_time,
            expires_at=stale_time + timedelta(hours=1),
            raw_metadata={"test": "stale_snapshot"},
        )
    )
    await db_session.commit()

    weather_res = await client.get(
        "/api/v1/weather/districts/IN-HP-LS/latest",
        headers=make_auth_headers(seeded_users["commander"]),
    )
    assert weather_res.status_code == 200
    losar = next(w for w in weather_res.json()["items"] if w["settlement_code"] == "LS-LOSAR")
    assert losar["freshness_status"] == "stale"


@pytest.mark.asyncio
async def test_complete_end_to_end_citizen_responder_commander_audit_workflow(
    client: AsyncClient,
    seeded_users,
    make_auth_headers,
) -> None:
    # 1. Citizen registers, submits idempotent offline report, replays without duplicate
    reg = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "e2e.citizen@frostline.in",
            "full_name": "Pema Dolma",
            "password": "WinterSafe#2026!",
            "district_code": "IN-HP-LS",
        },
    )
    assert reg.status_code == 201
    cit_headers = {"Authorization": f"Bearer {reg.json()['access_token']}"}
    idem_key = f"offline-{uuid.uuid4()}"

    report_payload = {
        "district_code": "IN-HP-LS",
        "settlement_code": "LS-LOSAR",
        "category": "blocked_road",
        "severity": "critical",
        "title": "Snowdrift blocking Kunzum approach near Losar",
        "description": "Heavy snow wall ~2m high blocking NH-505 outside Losar.",
        "latitude": 32.435,
        "longitude": 77.752,
    }
    first_submit = await client.post(
        "/api/v1/community/reports",
        json=report_payload,
        headers={**cit_headers, "Idempotency-Key": idem_key},
    )
    assert first_submit.status_code == 201
    report = first_submit.json()
    assert report["verification_status"] == "unverified"
    assert report["provenance"] == "estimated"

    replay_submit = await client.post(
        "/api/v1/community/reports",
        json=report_payload,
        headers={**cit_headers, "Idempotency-Key": idem_key},
    )
    assert replay_submit.status_code == 200
    assert replay_submit.json()["id"] == report["id"]
    assert replay_submit.json()["idempotent_replay"] is True

    # Citizen cannot escalate privileges to verify their own report or close a pass
    forbidden_verify = await client.post(
        f"/api/v1/community/reports/{report['id']}/verify",
        json={"verification_status": "responder_verified", "expected_version": report["version"]},
        headers=cit_headers,
    )
    assert forbidden_verify.status_code == 403

    # 2. Responder verifies report, closes Kunzum Pass, records verified demographics & fuel
    resp_headers = make_auth_headers(seeded_users["field_responder"])
    verified_rep = await client.post(
        f"/api/v1/community/reports/{report['id']}/verify",
        json={
            "verification_status": "responder_verified",
            "expected_version": report["version"],
            "notes": "Confirmed on site by BRO/patrol team.",
        },
        headers=resp_headers,
    )
    assert verified_rep.status_code == 200
    assert verified_rep.json()["provenance"] == "verified"

    pass_upd = await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "Field patrol confirmed snow blockage",
        },
        headers=resp_headers,
    )
    assert pass_upd.status_code == 200
    assert pass_upd.json()["operational_status"] == "closed"

    demo_upd = await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/demographics",
        json={
            "total_population": 250,
            "households": 55,
            "elderly_count": 32,
            "children_under_5_count": 18,
            "disabled_count": 6,
            "pregnant_lactating_count": 4,
            "chronic_medical_count": 8,
            "provenance": "verified",
            "source": "Panchayat winter register",
        },
        headers=resp_headers,
    )
    assert demo_upd.status_code == 200

    stock_upd = await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/inventory",
        json={
            "items": [
                {
                    "category": "heating_fuel",
                    "quantity": 800.0,
                    "unit": "kwh_equiv",
                }
            ],
            "provenance": "verified",
            "source": "Losar depot count",
        },
        headers=resp_headers,
    )
    assert stock_upd.status_code == 200

    # 3. Commander inspects warnings/shortages, compares scenarios, approves dispatch
    cmd_headers = make_auth_headers(seeded_users["commander"])
    warnings_res = await client.get(
        "/api/v1/community/districts/IN-HP-LS/warnings",
        headers=cit_headers,
    )
    assert warnings_res.status_code == 200
    assert any("Kunzum" in w["title"] for w in warnings_res.json()["items"])

    shortages_res = await client.get(
        "/api/v1/resources/districts/IN-HP-LS/shortages",
        headers=cmd_headers,
    )
    assert shortages_res.status_code == 200
    losar_surv = next(
        s for s in shortages_res.json() if s["settlement_code"] == "LS-LOSAR"
    )
    assert losar_surv["overall_status"] == "critical"

    s1 = await client.post(
        "/api/v1/twin/scenarios",
        json={
            "district_code": "IN-HP-LS",
            "name": "48h Moderate Snowfall",
            "duration_hours": 48,
            "snowfall_24h_cm_override": 20,
            "temperature_delta_c": -6,
            "wind_gusts_kmh_override": 40,
            "closed_pass_codes": ["PASS-KUNZUM"],
        },
        headers=cmd_headers,
    )
    s2 = await client.post(
        "/api/v1/twin/scenarios",
        json={
            "district_code": "IN-HP-LS",
            "name": "120h Extreme Blizzard",
            "duration_hours": 120,
            "snowfall_24h_cm_override": 55,
            "temperature_delta_c": -20,
            "wind_gusts_kmh_override": 85,
            "closed_pass_codes": ["PASS-KUNZUM", "PASS-ROHTANG"],
        },
        headers=cmd_headers,
    )
    assert s1.status_code == 201 and s2.status_code == 201
    assert s1.json()["is_simulated"] is True and s1.json()["provenance"] == "synthetic"

    cmp_res = await client.get(
        "/api/v1/twin/scenarios/compare",
        params={"run_ids": f"{s1.json()['id']},{s2.json()['id']}"},
        headers=cmd_headers,
    )
    assert cmp_res.status_code == 200
    assert len(cmp_res.json()["scenarios"]) == 2

    eval_alerts = await client.post(
        "/api/v1/ops/districts/IN-HP-LS/alerts/evaluate",
        headers=cmd_headers,
    )
    assert eval_alerts.status_code == 200

    action_create = await client.post(
        "/api/v1/ops/actions",
        json={
            "district_code": "IN-HP-LS",
            "settlement_code": "LS-LOSAR",
            "action_type": "supply_dispatch",
            "title": "Dispatch heating fuel convoy to Losar",
            "description": "Prioritize elderly households once NH-505 clears.",
        },
        headers=cmd_headers,
    )
    assert action_create.status_code == 201
    act = action_create.json()

    # Walk full 5-stage lifecycle: open -> acknowledged -> dispatched -> verified -> closed
    for next_status, needs_approval in [
        ("acknowledged", False),
        ("dispatched", True),
        ("verified", False),
        ("closed", True),
    ]:
        step_res = await client.post(
            f"/api/v1/ops/actions/{act['id']}/transition",
            json={
                "to_status": next_status,
                "expected_version": act["version"],
                "notes": f"E2E verified step {next_status}",
                "human_approval_confirmed": needs_approval,
            },
            headers=cmd_headers,
        )
        assert step_res.status_code == 200
        act = step_res.json()
        assert act["status"] == next_status

    # 4. Verify cryptographic SHA-256 audit ledger integrity across entire workflow
    audit_res = await client.get("/api/v1/audit/verify", headers=cmd_headers)
    assert audit_res.status_code == 200
    assert audit_res.json()["valid"] is True
    assert audit_res.json()["records"] >= 8
