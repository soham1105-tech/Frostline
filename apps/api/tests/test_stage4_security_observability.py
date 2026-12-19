"""Stage 4 TDD tests: Security hardening, structured logging, OpenTelemetry tracing & CloudWatch."""

from __future__ import annotations

import json
import logging
import uuid
from pathlib import Path

import pytest
from httpx import AsyncClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from frostline.core.config import get_settings
from frostline.core.logging import JsonLogFormatter
from frostline.db.models import User


@pytest.mark.asyncio
async def test_spoofed_x_forwarded_for_cannot_bypass_login_rate_limit(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("FROSTLINE_AUTH_RATE_LIMIT_PER_MIN", "3")
    monkeypatch.setenv("FROSTLINE_TRUSTED_PROXY_HOPS", "0")
    get_settings.cache_clear()
    try:
        for i in range(3):
            r = await client.post(
                "/api/v1/auth/login",
                json={"email": "nobody@frostline.in", "password": "wrong-password-123"},
                headers={"X-Forwarded-For": f"203.0.113.{i + 1}"},
            )
            assert r.status_code == 401

        # 4th request with a DIFFERENT spoofed X-Forwarded-For must STILL be rate-limited!
        r_blocked = await client.post(
            "/api/v1/auth/login",
            json={"email": "nobody@frostline.in", "password": "wrong-password-123"},
            headers={"X-Forwarded-For": "198.51.100.99"},
        )
        assert r_blocked.status_code == 429
        body = r_blocked.json()
        assert body["error"]["code"] == "rate_limit_exceeded"
        assert "request_id" in body["error"]
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_security_headers_csp_permissions_policy_and_sensitive_error_scrubbing(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    cmd_headers = make_auth_headers(seeded_users["commander"])
    r_metrics = await client.get("/api/v1/metrics", headers=cmd_headers)
    assert r_metrics.status_code == 200
    assert r_metrics.headers["content-security-policy"] == (
        "default-src 'none'; frame-ancestors 'none'"
    )
    assert "camera=(self)" in r_metrics.headers["permissions-policy"]
    assert "microphone=(self)" in r_metrics.headers["permissions-policy"]
    assert r_metrics.headers["cache-control"] == "no-store"

    # Validation error must scrub raw password values and attach request_id
    secret_pw = "SuperSecretShort!"  # noqa: S105
    r_val = await client.post(
        "/api/v1/auth/register",
        json={
            "email": "not-an-email",
            "full_name": "Test User",
            "password": secret_pw,
        },
        headers={"X-Request-ID": "req-scrub-check-01"},
    )
    assert r_val.status_code == 422
    assert secret_pw not in r_val.text
    val_body = r_val.json()
    assert val_body["error"]["request_id"] == "req-scrub-check-01"


def test_structured_json_logger_emits_extra_context_and_redacts_secrets() -> None:
    from frostline.core.logging import bind_log_context, reset_log_context

    tokens = bind_log_context(
        request_id="req-ctx-1234",
        correlation_id="corr-ctx-5678",
        trace_id="a" * 32,
        span_id="b" * 16,
    )
    try:
        formatter = JsonLogFormatter()
        record = logging.LogRecord(
            name="frostline.http",
            level=logging.INFO,
            pathname=__file__,
            lineno=1,
            msg="http_request",
            args=(),
            exc_info=None,
        )
        record.method = "POST"
        record.path = "/api/v1/auth/login"
        record.status_code = 200
        record.duration_ms = 14.2
        record.password = "NeverLogThisSecret"  # noqa: S105
        record.authorization = "Bearer top-secret-jwt"

        rendered = json.loads(formatter.format(record))
        assert rendered["request_id"] == "req-ctx-1234"
        assert rendered["correlation_id"] == "corr-ctx-5678"
        assert rendered["trace_id"] == "a" * 32
        assert rendered["span_id"] == "b" * 16
        assert rendered["method"] == "POST"
        assert rendered["status_code"] == 200
        assert rendered["duration_ms"] == 14.2
        assert rendered["password"] == "[REDACTED]"  # noqa: S105
        assert rendered["authorization"] == "[REDACTED]"
    finally:
        reset_log_context(tokens)


@pytest.mark.asyncio
async def test_opentelemetry_w3c_traceparent_propagation_across_http_db_and_outbox(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    from frostline.core.telemetry import (
        attach_in_memory_span_exporter_for_tests,
        detach_span_processor_for_tests,
    )

    exporter = InMemorySpanExporter()
    processor = attach_in_memory_span_exporter_for_tests(exporter)
    incoming_trace_id = uuid.uuid4().hex
    incoming_parent_span = uuid.uuid4().hex[:16]
    incoming_traceparent = f"00-{incoming_trace_id}-{incoming_parent_span}-01"

    try:
        cmd_headers = make_auth_headers(seeded_users["commander"])
        r = await client.patch(
            "/api/v1/geo/passes/PASS-KUNZUM/status",
            json={
                "operational_status": "restricted",
                "status_provenance": "verified",
                "status_source": "OTel trace verification",
            },
            headers={**cmd_headers, "traceparent": incoming_traceparent},
        )
        assert r.status_code == 200
        assert r.headers.get("traceparent", "").startswith(f"00-{incoming_trace_id}-")

        spans = exporter.get_finished_spans()
        span_names = {s.name for s in spans}
        assert "http.request" in span_names
        assert any(s.name == "outbox.enqueue" for s in spans)
        # Every recorded span for this request carries the exact W3C trace_id
        for s in spans:
            if s.name in {"http.request", "outbox.enqueue"}:
                assert f"{s.context.trace_id:032x}" == incoming_trace_id
    finally:
        detach_span_processor_for_tests(processor)


@pytest.mark.asyncio
async def test_deep_readiness_enriched_metrics_cloudwatch_emf_and_dashboard_artifacts(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    from frostline.core.telemetry import build_cloudwatch_emf_payload

    # 1. Deep readiness includes database, postgis, media_storage, outbox, weather_freshness
    r_ready = await client.get("/api/v1/ready")
    assert r_ready.status_code == 200
    ready_body = r_ready.json()
    assert ready_body["checks"]["database"]["status"] == "ok"
    assert ready_body["checks"]["postgis"]["status"] == "ok"
    assert ready_body["checks"]["media_storage"]["status"] == "ok"
    assert "outbox" in ready_body["checks"]
    assert "weather_freshness" in ready_body["checks"]

    # 2. Enriched /metrics includes outbox backlog/DLQ and weather freshness
    cit_headers = make_auth_headers(seeded_users["citizen"])
    cmd_headers = make_auth_headers(seeded_users["commander"])
    assert (await client.get("/api/v1/metrics", headers=cit_headers)).status_code == 403

    r_met = await client.get("/api/v1/metrics", headers=cmd_headers)
    assert r_met.status_code == 200
    met = r_met.json()
    assert "outbox" in met
    assert {"pending", "published", "failed", "dead_letter"}.issubset(met["outbox"].keys())
    assert "weather_freshness" in met
    assert "telemetry" in met

    # 3. CloudWatch EMF payload conforms to AWS EMF schema
    emf = build_cloudwatch_emf_payload(
        namespace="FROSTLINE/API",
        dimensions={"Environment": "production", "Route": "GET /api/v1/ready"},
        metrics={"LatencyMs": (12.5, "Milliseconds"), "ServerErrors": (0, "Count")},
        properties={"request_id": "req-emf-1"},
    )
    assert emf["_aws"]["CloudWatchMetrics"][0]["Namespace"] == "FROSTLINE/API"
    assert emf["LatencyMs"] == 12.5
    assert emf["ServerErrors"] == 0

    # 4. CloudWatch Dashboard & Alarms JSON definitions exist and parse cleanly
    repo_root = Path(__file__).resolve().parents[3]
    dash_path = repo_root / "infra" / "observability" / "cloudwatch-dashboard.json"
    alarms_path = repo_root / "infra" / "observability" / "cloudwatch-alarms.json"
    assert dash_path.is_file(), f"Missing {dash_path}"
    assert alarms_path.is_file(), f"Missing {alarms_path}"

    dash = json.loads(dash_path.read_text(encoding="utf-8"))
    alarms = json.loads(alarms_path.read_text(encoding="utf-8"))
    assert len(dash["widgets"]) >= 6
    alarm_names = {a["AlarmName"] for a in alarms["alarms"]}
    assert "frostline-api-5xx-high" in alarm_names
    assert "frostline-api-p95-latency-high" in alarm_names
    assert "frostline-outbox-dlq-nonzero" in alarm_names
    assert "frostline-weather-scheduler-failures" in alarm_names
