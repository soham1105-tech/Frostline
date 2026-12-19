"""Standalone / AWS Lambda EventBridge Scheduler worker for multi-district weather ingestion."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from frostline.core.logging import configure_logging
from frostline.db.session import get_engine, get_session_factory
from frostline.weather.service import sync_all_active_districts_weather

logger = logging.getLogger(__name__)


async def run_scheduled_weather_job(
    *, trigger_source: str = "eventbridge_scheduler_lambda"
) -> dict[str, Any]:
    """Execute advisory-locked multi-district weather sync and return JSON-serializable summary."""
    async with get_session_factory()() as session:
        result = await sync_all_active_districts_weather(
            session, trigger_source=trigger_source
        )
        return result.model_dump(mode="json")


def lambda_handler(event: dict[str, Any] | None = None, _context: Any = None) -> dict[str, Any]:
    """AWS Lambda entrypoint triggered by EventBridge Scheduler or SQS."""
    configure_logging()
    source = (event or {}).get("source", "eventbridge_scheduler_lambda")
    summary = asyncio.run(run_scheduled_weather_job(trigger_source=str(source)))
    logger.info("Weather worker completed: %s", json.dumps(summary, default=str))
    return {"statusCode": 200, "body": summary}


if __name__ == "__main__":
    configure_logging()

    async def _cli() -> None:
        try:
            summary = await run_scheduled_weather_job(trigger_source="cli_worker")
            print(json.dumps(summary, indent=2, default=str))
        finally:
            await get_engine().dispose()

    asyncio.run(_cli())
