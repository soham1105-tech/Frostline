"""Real LocalStack AWS SDK integration tests: S3 SSE-KMS + EventBridge + SQS + Idempotent Worker.

Runs genuine boto3 calls against LocalStack (http://127.0.0.1:4566) when running.
Never mocks or fabricates AWS responses — skips cleanly only if LocalStack is offline.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import uuid

import boto3
import httpx
import pytest
from botocore.config import Config
from httpx import AsyncClient
from PIL import Image, ImageDraw
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.core.config import get_settings
from frostline.db.models import User
from frostline.events.models import DomainOutboxEvent, OutboxStatus, ProcessedEvent
from frostline.vision.models import VisualReport
from frostline.workers.sqs_poller import (
    inspect_aws_pipeline_status,
    poll_sqs_queue_once,
    run_aws_pipeline_cycle,
)

LOCALSTACK_URL = os.environ.get("AWS_ENDPOINT_URL", "http://127.0.0.1:4566")
LOCALSTACK_REGION = "ap-south-1"
LOCALSTACK_BUCKET = "frostline-evidence-local"
LOCALSTACK_BUS = "frostline-events-local"


def _localstack_available() -> bool:
    try:
        resp = httpx.get(f"{LOCALSTACK_URL}/_localstack/health", timeout=2.0)
        return resp.status_code == 200
    except Exception:  # noqa: BLE001
        return False


def _make_photo_bytes() -> bytes:
    img = Image.new("RGB", (320, 200), color=(225, 232, 240))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 110, 300, 185], fill=(95, 105, 118))
    draw.polygon([(40, 110), (140, 35), (250, 110)], fill=(242, 246, 250))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


def _ls_boto(service: str):
    kwargs = {
        "region_name": LOCALSTACK_REGION,
        "endpoint_url": LOCALSTACK_URL,
        "aws_access_key_id": "test",
        "aws_secret_access_key": "test",
    }
    if service == "s3":
        kwargs["config"] = Config(s3={"addressing_style": "path"})
    return boto3.client(service, **kwargs)


@pytest.mark.asyncio
async def test_localstack_end_to_end_s3_eventbridge_sqs_worker_and_idempotency(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify real S3 upload -> Outbox -> EventBridge -> SQS -> Idempotent Worker on LocalStack."""
    if not _localstack_available():
        pytest.skip(f"LocalStack not reachable at {LOCALSTACK_URL}")

    # Ensure LocalStack resources exist (idempotent)
    s3 = _ls_boto("s3")
    sqs = _ls_boto("sqs")
    events = _ls_boto("events")
    kms = _ls_boto("kms")

    try:
        s3.head_bucket(Bucket=LOCALSTACK_BUCKET)
    except Exception:  # noqa: BLE001
        s3.create_bucket(
            Bucket=LOCALSTACK_BUCKET,
            CreateBucketConfiguration={"LocationConstraint": LOCALSTACK_REGION},
        )

    aliases = kms.list_aliases().get("Aliases", [])
    alias_hit = next(
        (a for a in aliases if a.get("AliasName") == "alias/frostline-evidence-local"), None
    )
    if alias_hit and alias_hit.get("TargetKeyId"):
        kms_key_id = alias_hit["TargetKeyId"]
    else:
        kms_key_id = kms.create_key(Description="FROSTLINE test key")["KeyMetadata"]["KeyId"]
        kms.create_alias(AliasName="alias/frostline-evidence-local", TargetKeyId=kms_key_id)

    dlq_url = sqs.create_queue(QueueName="frostline-events-dlq")["QueueUrl"]
    dlq_arn = sqs.get_queue_attributes(QueueUrl=dlq_url, AttributeNames=["QueueArn"])[
        "Attributes"
    ]["QueueArn"]
    queue_url = sqs.create_queue(
        QueueName="frostline-events-queue",
        Attributes={
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": dlq_arn, "maxReceiveCount": "3"})
        },
    )["QueueUrl"]
    queue_arn = sqs.get_queue_attributes(QueueUrl=queue_url, AttributeNames=["QueueArn"])[
        "Attributes"
    ]["QueueArn"]

    try:
        events.describe_event_bus(Name=LOCALSTACK_BUS)
    except Exception:  # noqa: BLE001
        events.create_event_bus(Name=LOCALSTACK_BUS)
    events.put_rule(
        Name="frostline-platform-to-sqs",
        EventBusName=LOCALSTACK_BUS,
        EventPattern=json.dumps({"source": ["frostline.platform"]}),
        State="ENABLED",
    )
    events.put_targets(
        Rule="frostline-platform-to-sqs",
        EventBusName=LOCALSTACK_BUS,
        Targets=[{"Id": "frostline-sqs-target", "Arn": queue_arn}],
    )
    # Drain any stale queue messages from earlier runs so assertions are exact
    sqs.purge_queue(QueueUrl=queue_url)

    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test")
    monkeypatch.setenv("AWS_REGION", LOCALSTACK_REGION)
    monkeypatch.setenv("AWS_ENDPOINT_URL", LOCALSTACK_URL)
    monkeypatch.setenv("FROSTLINE_MEDIA_STORAGE_BACKEND", "s3")
    monkeypatch.setenv("FROSTLINE_MEDIA_S3_BUCKET", LOCALSTACK_BUCKET)
    monkeypatch.setenv("FROSTLINE_MEDIA_S3_KMS_KEY_ID", kms_key_id)
    monkeypatch.setenv("FROSTLINE_EVENTBRIDGE_BUS_NAME", LOCALSTACK_BUS)
    monkeypatch.setenv("FROSTLINE_SQS_QUEUE_URL", queue_url)
    monkeypatch.setenv("FROSTLINE_SQS_DLQ_URL", dlq_url)
    get_settings.cache_clear()

    try:
        cit_h = make_auth_headers(seeded_users["citizen"])
        cmd_h = make_auth_headers(seeded_users["commander"])

        # 1. Citizen submits emergency photograph -> stored in real LocalStack S3 with SSE-KMS
        photo_resp = await client.post(
            "/api/v1/visual/reports",
            data={
                "district_code": "IN-HP-LS",
                "settlement_code": "LS-LOSAR",
                "latitude": "32.4375",
                "longitude": "77.7506",
                "gps_accuracy_m": "18",
                "gps_permission_granted": "true",
                "citizen_category": "snow_blocked_road",
                "citizen_description": "Heavy snowdrift blocking Kunzum approach road.",
            },
            files={"image": ("kunzum_block.jpg", _make_photo_bytes(), "image/jpeg")},
            headers={**cit_h, "Idempotency-Key": str(uuid.uuid4())},
        )
        assert photo_resp.status_code == 201
        report = photo_resp.json()
        db_report = await db_session.get(VisualReport, uuid.UUID(report["id"]))
        assert db_report is not None
        assert db_report.image_storage_backend == "s3"
        assert db_report.image_storage_bucket == LOCALSTACK_BUCKET
        s3_key = db_report.image_storage_key

        # Verify Bedrock/Strands honestly stays unconfigured under LocalStack (never faked!)
        agent_st = await client.get("/api/v1/agent/status", headers=cmd_h)
        assert agent_st.status_code == 200
        assert agent_st.json()["status"] == "unconfigured"

        # 2. Verify object genuinely exists in LocalStack S3 with SSE-KMS & matching SHA-256
        head = s3.head_object(Bucket=LOCALSTACK_BUCKET, Key=s3_key)
        assert head["ContentType"] == "image/jpeg"
        assert head["ServerSideEncryption"] == "aws:kms"
        s3_bytes = s3.get_object(Bucket=LOCALSTACK_BUCKET, Key=s3_key)["Body"].read()
        assert hashlib.sha256(s3_bytes).hexdigest() == report["image_sha256"]

        # Authenticated API image fetch serves directly from LocalStack S3
        img_resp = await client.get(f"/api/v1/visual/reports/{report['id']}/image", headers=cmd_h)
        assert img_resp.status_code == 200
        assert img_resp.content == s3_bytes

        # 3. Verify PostgreSQL transactional outbox row was persisted in same transaction
        outbox_rows = (
            await db_session.execute(
                select(DomainOutboxEvent)
                .where(DomainOutboxEvent.district_code == "IN-HP-LS")
                .where(DomainOutboxEvent.event_type == "visual.incident_submitted")
            )
        ).scalars().all()
        assert len(outbox_rows) >= 1
        target_evt = outbox_rows[-1]
        assert target_evt.status == OutboxStatus.PENDING.value

        # 4-6. Execute real AWS cycle: Outbox -> EventBridge -> SQS -> Idempotent Worker
        cycle = await run_aws_pipeline_cycle(db_session, district_code="IN-HP-LS")
        assert cycle["outbox_publish"]["publisher_backend"] == "aws_eventbridge"
        assert cycle["outbox_publish"]["published"] >= 1
        assert cycle["sqs_consume"]["configured"] is True
        assert cycle["sqs_consume"]["received"] >= 1
        assert cycle["sqs_consume"]["processed"] >= 1
        assert cycle["sqs_consume"]["deleted"] == cycle["sqs_consume"]["received"]

        # Verify PostgreSQL processed_events recorded the real SQS consumption
        processed_row = (
            await db_session.execute(
                select(ProcessedEvent).where(ProcessedEvent.event_id == target_evt.event_id)
            )
        ).scalar_one_or_none()
        assert processed_row is not None
        assert processed_row.status == "processed"

        # 7. Verify idempotency: re-deliver exact same event to LocalStack SQS -> ignored safely!
        dup_envelope = {
            "source": "frostline.platform",
            "detail": {
                "sequence_no": target_evt.sequence_no,
                "event_id": str(target_evt.event_id),
                "schema_version": target_evt.schema_version,
                "event_type": target_evt.event_type,
                "district_code": target_evt.district_code,
                "aggregate_type": target_evt.aggregate_type,
                "aggregate_id": target_evt.aggregate_id,
                "severity": target_evt.severity,
                "provenance": target_evt.provenance,
                "correlation_id": target_evt.correlation_id,
                "payload": target_evt.payload,
                "created_at": target_evt.created_at.isoformat(),
            },
        }
        sqs.send_message(QueueUrl=queue_url, MessageBody=json.dumps(dup_envelope))
        dup_res = await poll_sqs_queue_once(db_session, queue_url=queue_url, wait_seconds=1)
        assert dup_res["received"] == 1
        assert dup_res["duplicates_ignored"] == 1
        assert dup_res["processed"] == 0
        assert dup_res["deleted"] == 1

        # 8. Verify live AWS pipeline status endpoint reports connected S3, EventBridge & SQS
        status_resp = await client.get(
            "/api/v1/events/districts/IN-HP-LS/aws-pipeline", headers=cmd_h
        )
        assert status_resp.status_code == 200
        status_body = status_resp.json()
        assert status_body["mode"] == "localstack"
        assert status_body["s3"]["status"] == "connected"
        assert status_body["s3"]["object_count"] >= 1
        assert status_body["eventbridge"]["status"] == "connected"
        assert status_body["sqs"]["status"] == "connected"
        assert status_body["processed_events_total"] >= 1
        # Also confirm helper function matches endpoint
        direct_status = await inspect_aws_pipeline_status(db_session, district_code="IN-HP-LS")
        assert direct_status["s3"]["status"] == "connected"
    finally:
        get_settings.cache_clear()
