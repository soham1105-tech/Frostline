"""Stage 5 TDD tests: Outbox Relay & SQS Idempotent Event Processor Lambda handlers."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.db.models import User


@pytest.mark.asyncio
async def test_outbox_relay_worker_publishes_pending_events_idempotently(
    db_session: AsyncSession,
) -> None:
    from frostline.events.models import OutboxStatus
    from frostline.events.publisher import enqueue_domain_event
    from frostline.workers.outbox_relay import run_outbox_relay_batch

    evt = await enqueue_domain_event(
        db_session,
        event_type="pass.status_changed",
        district_code="IN-HP-LS",
        aggregate_type="mountain_pass",
        aggregate_id="PASS-KUNZUM",
        severity="critical",
        provenance="verified",
        correlation_id="corr-relay-1",
        payload={"previous_status": "open", "new_status": "closed"},
    )
    await db_session.commit()

    res1 = await run_outbox_relay_batch(db_session, batch_size=25)
    assert res1["published"] == 1
    assert res1["failed"] == 0
    await db_session.refresh(evt)
    assert evt.status == OutboxStatus.PUBLISHED.value

    # Re-running relay when queue is drained is a safe no-op
    res2 = await run_outbox_relay_batch(db_session, batch_size=25)
    assert res2["attempted"] == 0
    assert res2["published"] == 0


@pytest.mark.asyncio
async def test_sqs_event_processor_deduplicates_reassesses_and_reports_partial_batch_failures(
    db_session: AsyncSession,
    seeded_users: dict[str, User],
) -> None:
    from frostline.workers.event_processor import process_sqs_event_batch

    event_id_1 = str(uuid.uuid4())
    event_id_2 = str(uuid.uuid4())
    now_iso = datetime.now(UTC).isoformat()

    eb_detail_pass = {
        "sequence_no": 101,
        "event_id": event_id_1,
        "schema_version": "1.0",
        "event_type": "pass.status_changed",
        "district_code": "IN-HP-LS",
        "aggregate_type": "mountain_pass",
        "aggregate_id": "PASS-KUNZUM",
        "severity": "critical",
        "provenance": "verified",
        "correlation_id": "corr-sqs-1",
        "causation_id": None,
        "payload": {"pass_code": "PASS-KUNZUM", "new_status": "closed"},
        "created_at": now_iso,
    }
    eb_detail_emergency = {
        "sequence_no": 102,
        "event_id": event_id_2,
        "schema_version": "1.0",
        "event_type": "emergency.report_submitted",
        "district_code": "IN-HP-LS",
        "aggregate_type": "community_report",
        "aggregate_id": str(uuid.uuid4()),
        "severity": "critical",
        "provenance": "estimated",
        "correlation_id": "corr-sqs-2",
        "causation_id": None,
        "payload": {"category": "emergency_assistance", "severity": "critical"},
        "created_at": now_iso,
    }

    # SQS batch containing: 1 valid EventBridge pass event, 1 valid emergency, 1 poison record
    sqs_event = {
        "Records": [
            {
                "messageId": "msg-pass-1",
                "body": json.dumps({"source": "frostline.platform", "detail": eb_detail_pass}),
            },
            {
                "messageId": "msg-emerg-2",
                "body": json.dumps({"source": "frostline.platform", "detail": eb_detail_emergency}),
            },
            {
                "messageId": "msg-poison-3",
                "body": "{not-valid-json",
            },
        ]
    }

    out1 = await process_sqs_event_batch(db_session, sqs_event)
    # Only the poison message is returned in batchItemFailures so healthy messages commit cleanly!
    assert out1["batchItemFailures"] == [{"itemIdentifier": "msg-poison-3"}]
    assert out1["processed"] == 2
    assert out1["duplicates_ignored"] == 0
    assert out1["escalations_flagged"] == 1

    # Redelivering the exact same two valid SQS messages -> idempotently ignored!
    redelivery = {
        "Records": [sqs_event["Records"][0], sqs_event["Records"][1]],
    }
    out2 = await process_sqs_event_batch(db_session, redelivery)
    assert out2["batchItemFailures"] == []
    assert out2["processed"] == 0
    assert out2["duplicates_ignored"] == 2


def test_lambda_handlers_importable_and_worker_resolves_rds_secret_in_production(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify all 3 Lambda entrypoints are callable and production workers resolve RDS secrets."""
    import importlib

    from frostline.core import config as config_mod

    for dotted in (
        "frostline.weather.worker:lambda_handler",
        "frostline.workers.outbox_relay:lambda_handler",
        "frostline.workers.event_processor:lambda_handler",
    ):
        module_name, attr_name = dotted.split(":")
        mod = importlib.import_module(module_name)
        assert callable(getattr(mod, attr_name)), f"{dotted} must be callable"

    # Simulate AWS Secrets Manager RDS JSON secret resolution for production worker (no JWT secret!)
    expected_arn = "arn:aws:secretsmanager:ap-south-1:111122223333:secret:frostline/prod/db"

    def _fake_resolve(secret_arn: str, region: str) -> tuple[str, str]:
        assert secret_arn == expected_arn
        assert region == "ap-south-1"
        return (
            "postgresql+asyncpg://frostline:s3cr%40t@rds.internal:5432/frostline?ssl=require",
            "postgresql+psycopg://frostline:s3cr%40t@rds.internal:5432/frostline?sslmode=require",
        )

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_SYNC", raising=False)
    monkeypatch.setattr(config_mod, "_resolve_db_urls_from_secrets_manager", _fake_resolve)
    settings = config_mod.Settings(
        _env_file=None,
        FROSTLINE_ENV="production",
        FROSTLINE_RUNTIME_ROLE="worker",
        AWS_REGION="ap-south-1",
        FROSTLINE_DB_SECRET_ARN=expected_arn,
        FROSTLINE_SCHEDULER_MODE="external",
        FROSTLINE_WEATHER_SCHEDULER_ENABLED=False,
    )
    assert "rds.internal:5432/frostline?ssl=require" in settings.database_url
    assert "rds.internal:5432/frostline?sslmode=require" in settings.database_url_sync
    assert settings.runtime_role == "worker"

