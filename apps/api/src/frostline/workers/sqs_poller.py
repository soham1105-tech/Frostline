"""Real AWS SDK (boto3) SQS poller & live AWS pipeline inspector for LocalStack and AWS."""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime
from typing import Any

import boto3
from botocore.config import Config as BotoConfig
from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.core.config import get_settings
from frostline.events.models import ProcessedEvent
from frostline.events.publisher import get_outbox_status_counts, publish_pending_outbox_events
from frostline.workers.event_processor import CONSUMER_NAME, process_sqs_event_batch

logger = logging.getLogger("frostline.workers.sqs_poller")


def _boto_client(service: str) -> Any:
    settings = get_settings()
    kwargs: dict[str, Any] = {"region_name": settings.aws_region}
    if settings.aws_endpoint_url:
        kwargs["endpoint_url"] = settings.aws_endpoint_url
        if service == "s3":
            kwargs["config"] = BotoConfig(s3={"addressing_style": "path"})
    return boto3.client(service, **kwargs)


def _receive_sqs_messages_sync(queue_url: str, max_messages: int, wait_seconds: int) -> list[dict]:
    sqs = _boto_client("sqs")
    resp = sqs.receive_message(
        QueueUrl=queue_url,
        MaxNumberOfMessages=max(1, min(10, max_messages)),
        WaitTimeSeconds=max(0, min(5, wait_seconds)),
        AttributeNames=["ApproximateReceiveCount", "SentTimestamp"],
    )
    return list(resp.get("Messages") or [])


def _delete_sqs_message_sync(queue_url: str, receipt_handle: str) -> None:
    sqs = _boto_client("sqs")
    sqs.delete_message(QueueUrl=queue_url, ReceiptHandle=receipt_handle)


async def poll_sqs_queue_once(
    session: AsyncSession,
    *,
    queue_url: str | None = None,
    max_messages: int = 10,
    wait_seconds: int = 1,
    consumer_name: str = CONSUMER_NAME,
) -> dict[str, Any]:
    """Receive real SQS messages via boto3, run idempotent worker, delete succeeded receipts."""
    settings = get_settings()
    resolved_url = queue_url or settings.sqs_queue_url
    if not resolved_url:
        return {
            "configured": False,
            "received": 0,
            "processed": 0,
            "duplicates_ignored": 0,
            "failed": 0,
            "deleted": 0,
            "escalations_flagged": 0,
            "message_ids": [],
        }

    messages = await asyncio.to_thread(
        _receive_sqs_messages_sync, resolved_url, max_messages, wait_seconds
    )
    if not messages:
        return {
            "configured": True,
            "received": 0,
            "processed": 0,
            "duplicates_ignored": 0,
            "failed": 0,
            "deleted": 0,
            "escalations_flagged": 0,
            "message_ids": [],
        }

    sqs_event = {
        "Records": [
            {
                "messageId": m["MessageId"],
                "body": m["Body"],
            }
            for m in messages
        ]
    }
    batch_res = await process_sqs_event_batch(session, sqs_event, consumer_name=consumer_name)
    failed_ids = {item["itemIdentifier"] for item in batch_res["batchItemFailures"]}

    deleted = 0
    for m in messages:
        if m["MessageId"] not in failed_ids:
            await asyncio.to_thread(_delete_sqs_message_sync, resolved_url, m["ReceiptHandle"])
            deleted += 1

    return {
        "configured": True,
        "received": len(messages),
        "processed": batch_res["processed"],
        "duplicates_ignored": batch_res["duplicates_ignored"],
        "failed": len(failed_ids),
        "deleted": deleted,
        "escalations_flagged": batch_res["escalations_flagged"],
        "message_ids": [m["MessageId"] for m in messages],
    }


async def run_aws_pipeline_cycle(
    session: AsyncSession,
    *,
    district_code: str | None = None,
    max_messages: int = 10,
) -> dict[str, Any]:
    """Execute one real end-to-end AWS cycle: Outbox -> EventBridge -> SQS -> Idempotent Worker."""
    publish_res = await publish_pending_outbox_events(
        session,
        district_code=district_code,
        batch_size=max_messages,
    )
    # Give EventBridge -> SQS routing a brief settle window when events were just published
    if publish_res.published > 0 and publish_res.publisher_backend == "aws_eventbridge":
        await asyncio.sleep(0.35)

    sqs_res = await poll_sqs_queue_once(
        session,
        max_messages=max_messages,
        wait_seconds=1 if publish_res.published > 0 else 0,
    )
    return {
        "executed_at": datetime.now(UTC).isoformat(),
        "outbox_publish": publish_res.model_dump(mode="json"),
        "sqs_consume": sqs_res,
    }


def _probe_aws_services_sync() -> dict[str, Any]:
    """Perform genuine boto3 health probes against S3, EventBridge, and SQS (never faked)."""
    settings = get_settings()
    mode = (
        "localstack"
        if settings.aws_endpoint_url
        else ("aws_cloud" if settings.media_storage_backend == "s3" else "local_dev")
    )

    s3_info: dict[str, Any] = {
        "configured": settings.media_storage_backend == "s3" and bool(settings.media_s3_bucket),
        "status": "unconfigured",
        "bucket": settings.media_s3_bucket,
        "kms_configured": bool(settings.media_s3_kms_key_id),
    }
    if s3_info["configured"]:
        try:
            s3 = _boto_client("s3")
            s3.head_bucket(Bucket=settings.media_s3_bucket)
            listed = s3.list_objects_v2(
                Bucket=settings.media_s3_bucket,
                Prefix=settings.media_s3_prefix,
                MaxKeys=100,
            )
            s3_info["status"] = "connected"
            s3_info["object_count"] = int(listed.get("KeyCount", 0))
        except Exception as exc:  # noqa: BLE001
            s3_info["status"] = "error"
            s3_info["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"

    eb_info: dict[str, Any] = {
        "configured": bool(settings.eventbridge_bus_name),
        "status": "unconfigured",
        "bus_name": settings.eventbridge_bus_name,
    }
    if eb_info["configured"]:
        try:
            eb = _boto_client("events")
            eb.describe_event_bus(Name=settings.eventbridge_bus_name)
            rules = eb.list_rules(EventBusName=settings.eventbridge_bus_name).get("Rules", [])
            eb_info["status"] = "connected"
            eb_info["active_rules"] = len([r for r in rules if r.get("State") == "ENABLED"])
        except Exception as exc:  # noqa: BLE001
            eb_info["status"] = "error"
            eb_info["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"

    sqs_info: dict[str, Any] = {
        "configured": bool(settings.sqs_queue_url),
        "status": "unconfigured",
        "queue_url": settings.sqs_queue_url,
        "dlq_url": settings.sqs_dlq_url,
    }
    if sqs_info["configured"]:
        try:
            sqs = _boto_client("sqs")
            attrs = sqs.get_queue_attributes(
                QueueUrl=settings.sqs_queue_url,
                AttributeNames=[
                    "ApproximateNumberOfMessages",
                    "ApproximateNumberOfMessagesNotVisible",
                ],
            )["Attributes"]
            sqs_info["status"] = "connected"
            sqs_info["messages_available"] = int(attrs.get("ApproximateNumberOfMessages", 0))
            sqs_info["messages_in_flight"] = int(
                attrs.get("ApproximateNumberOfMessagesNotVisible", 0)
            )
            if settings.sqs_dlq_url:
                dlq_attrs = sqs.get_queue_attributes(
                    QueueUrl=settings.sqs_dlq_url,
                    AttributeNames=["ApproximateNumberOfMessages"],
                )["Attributes"]
                sqs_info["dlq_messages"] = int(dlq_attrs.get("ApproximateNumberOfMessages", 0))
        except Exception as exc:  # noqa: BLE001
            sqs_info["status"] = "error"
            sqs_info["error"] = f"{type(exc).__name__}: {str(exc)[:180]}"

    return {
        "mode": mode,
        "aws_region": settings.aws_region,
        "endpoint_url": settings.aws_endpoint_url,
        "s3": s3_info,
        "eventbridge": eb_info,
        "sqs": sqs_info,
    }


async def inspect_aws_pipeline_status(
    session: AsyncSession,
    *,
    district_code: str,
) -> dict[str, Any]:
    """Return real AWS S3/EventBridge/SQS health + PostgreSQL outbox & processed worker logs."""
    aws_probe = await asyncio.to_thread(_probe_aws_services_sync)
    outbox_counts = await get_outbox_status_counts(session, district_code=district_code)
    total_processed = int(
        (
            await session.execute(
                select(func.count(ProcessedEvent.event_id)).where(
                    ProcessedEvent.district_code == district_code
                )
            )
        ).scalar_one()
    )
    recent_rows = (
        await session.execute(
            select(ProcessedEvent)
            .where(ProcessedEvent.district_code == district_code)
            .order_by(desc(ProcessedEvent.processed_at))
            .limit(8)
        )
    ).scalars().all()

    return {
        "checked_at": datetime.now(UTC).isoformat(),
        "district_code": district_code,
        **aws_probe,
        "outbox_counts": outbox_counts,
        "processed_events_total": total_processed,
        "recent_processed_events": [
            {
                "event_id": str(r.event_id),
                "event_type": r.event_type,
                "consumer_name": r.consumer_name,
                "status": r.status,
                "result_summary": r.result_summary,
                "processed_at": r.processed_at.isoformat(),
            }
            for r in recent_rows
        ],
    }
