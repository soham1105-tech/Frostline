"""Outbox Relay Lambda worker: drains domain_outbox_events to Amazon EventBridge."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from frostline.core.logging import configure_logging
from frostline.core.telemetry import init_telemetry
from frostline.db.session import get_session_factory
from frostline.events.publisher import publish_pending_outbox_events

logger = logging.getLogger("frostline.workers.outbox_relay")


async def run_outbox_relay_batch(
    session: AsyncSession,
    *,
    district_code: str | None = None,
    batch_size: int = 50,
) -> dict[str, Any]:
    res = await publish_pending_outbox_events(
        session,
        district_code=district_code,
        batch_size=batch_size,
    )
    return res.model_dump(mode="json")


def lambda_handler(event: dict[str, Any] | None = None, _context: Any = None) -> dict[str, Any]:
    """AWS Lambda handler invoked by EventBridge Scheduler (rate(1 minute))."""
    configure_logging()
    init_telemetry()
    payload = event or {}
    batch_size = int(payload.get("batch_size", 50))
    district_code = payload.get("district_code")

    async def _run() -> dict[str, Any]:
        async with get_session_factory()() as session:
            return await run_outbox_relay_batch(
                session,
                district_code=district_code,
                batch_size=batch_size,
            )

    summary = asyncio.run(_run())
    logger.info("outbox_relay_completed", extra={"summary": summary})
    return {"statusCode": 200, "body": summary}


if __name__ == "__main__":
    print(json.dumps(lambda_handler({}), indent=2))
