"""SQS Idempotent Event Processor Lambda with partial batch failure reporting."""

from __future__ import annotations

import asyncio
import json
import logging
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from frostline.core.logging import bind_log_context, configure_logging, reset_log_context
from frostline.core.telemetry import get_tracer, init_telemetry
from frostline.db.session import get_session_factory
from frostline.events.models import DomainOutboxEvent
from frostline.events.publisher import consume_event_idempotently
from frostline.isolation.router import compute_district_isolation

logger = logging.getLogger("frostline.workers.event_processor")

CONSUMER_NAME = "frostline-sqs-event-processor-v1"
_REASSESSMENT_EVENT_TYPES = frozenset(
    {
        "pass.status_changed",
        "road.status_changed",
        "weather.updated",
        "resource.inventory_updated",
    }
)
_ESCALATION_EVENT_TYPES = frozenset(
    {
        "emergency.report_submitted",
        "visual.incident_submitted",
    }
)


def _parse_sqs_record_to_envelope(body_str: str) -> DomainOutboxEvent:
    raw = json.loads(body_str)
    # Unwrap EventBridge envelope ({"source": ..., "detail": {...}}) or raw event dict
    detail = raw.get("detail") if isinstance(raw, dict) and "detail" in raw else raw
    if not isinstance(detail, dict):
        raise ValueError("SQS message body is not a valid FROSTLINE event envelope.")

    event_id = uuid.UUID(str(detail["event_id"]))
    district_code = str(detail["district_code"])
    event_type = str(detail["event_type"])
    created_raw = detail.get("created_at")
    created_at = (
        datetime.fromisoformat(str(created_raw).replace("Z", "+00:00"))
        if created_raw
        else datetime.now(UTC)
    )

    return DomainOutboxEvent(
        sequence_no=int(detail.get("sequence_no", 0)),
        event_id=event_id,
        schema_version=str(detail.get("schema_version", "1.0")),
        event_type=event_type,
        district_code=district_code,
        aggregate_type=str(detail.get("aggregate_type", "unknown")),
        aggregate_id=str(detail.get("aggregate_id", "unknown")),
        severity=str(detail.get("severity", "info")),
        provenance=str(detail.get("provenance", "estimated")),
        correlation_id=str(detail.get("correlation_id", str(event_id))),
        causation_id=detail.get("causation_id"),
        payload=detail.get("payload") if isinstance(detail.get("payload"), dict) else {},
        created_at=created_at,
    )


async def _handle_domain_event(
    session: AsyncSession,
    event: DomainOutboxEvent,
) -> dict[str, Any]:
    """Deterministic event side-effects; NEVER auto-dispatches human-approved emergency actions."""
    summary: dict[str, Any] = {
        "event_type": event.event_type,
        "district_code": event.district_code,
        "needs_commander_escalation": False,
    }
    if event.event_type in _REASSESSMENT_EVENT_TYPES:
        rankings, _evaluated_at = await compute_district_isolation(
            session, event.district_code
        )
        critical_settlements = [
            item.settlement_code for item in rankings if item.risk_band == "critical"
        ]
        summary["reassessed_settlements"] = len(rankings)
        summary["critical_settlements"] = critical_settlements
    elif event.event_type in _ESCALATION_EVENT_TYPES:
        is_urgent = event.severity in {"critical", "high"}
        summary["needs_commander_escalation"] = is_urgent
        summary["human_approval_required"] = True

    return summary


async def process_sqs_event_batch(
    session: AsyncSession,
    sqs_event: dict[str, Any],
    *,
    consumer_name: str = CONSUMER_NAME,
) -> dict[str, Any]:
    """Process an SQS event batch with idempotency and SQS partial batch failure reporting."""
    records = sqs_event.get("Records") or []
    failures: list[dict[str, str]] = []
    processed = 0
    duplicates_ignored = 0
    escalations_flagged = 0

    tracer = get_tracer("frostline.workers")

    for rec in records:
        msg_id = str(rec.get("messageId") or uuid.uuid4())
        body_str = str(rec.get("body") or "")
        try:
            evt = _parse_sqs_record_to_envelope(body_str)
            ctx_tokens = bind_log_context(correlation_id=evt.correlation_id)
            try:
                with tracer.start_as_current_span(
                    "worker.sqs.consume",
                    attributes={
                        "frostline.event_type": evt.event_type,
                        "frostline.district_code": evt.district_code,
                        "frostline.event_id": str(evt.event_id),
                    },
                ):
                    result = await consume_event_idempotently(
                        session,
                        consumer_name=consumer_name,
                        event=evt,
                        handler=_handle_domain_event,
                    )
                if result.duplicate_ignored:
                    duplicates_ignored += 1
                else:
                    processed += 1
                    if result.result_summary.get("needs_commander_escalation"):
                        escalations_flagged += 1
            finally:
                reset_log_context(ctx_tokens)
        except Exception as exc:  # noqa: BLE001
            await session.rollback()
            logger.warning(
                "sqs_record_failed",
                extra={"message_id": msg_id, "error_type": type(exc).__name__},
            )
            failures.append({"itemIdentifier": msg_id})

    return {
        "batchItemFailures": failures,
        "processed": processed,
        "duplicates_ignored": duplicates_ignored,
        "escalations_flagged": escalations_flagged,
    }


def lambda_handler(event: dict[str, Any], _context: Any = None) -> dict[str, Any]:
    """AWS Lambda entrypoint mapped to SQS with ReportBatchItemFailures enabled."""
    configure_logging()
    init_telemetry()

    async def _run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            return await process_sqs_event_batch(session, event)

    result = asyncio.run(_run())
    logger.info(
        "sqs_batch_completed",
        extra={
            "processed": result["processed"],
            "duplicates_ignored": result["duplicates_ignored"],
            "failures": len(result["batchItemFailures"]),
        },
    )
    # Return AWS SQS partial batch failure format cleanly
    return {"batchItemFailures": result["batchItemFailures"]}
