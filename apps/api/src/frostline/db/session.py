"""Async SQLAlchemy engine, pool telemetry, and FastAPI session dependency."""

from __future__ import annotations

import logging
from collections.abc import AsyncGenerator
from functools import lru_cache
from typing import Any

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from frostline.core.config import get_settings
from frostline.core.telemetry import instrument_sqlalchemy_engine

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_engine() -> AsyncEngine:
    settings = get_settings()
    engine = create_async_engine(
        settings.database_url,
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_recycle=settings.db_pool_recycle_seconds,
        pool_timeout=30,
    )
    instrument_sqlalchemy_engine(engine)
    return engine


def get_pool_stats() -> dict[str, Any]:
    pool = get_engine().pool
    stats: dict[str, Any] = {"pool_class": type(pool).__name__}
    for attr in ("size", "checkedin", "checkedout", "overflow"):
        fn = getattr(pool, attr, None)
        if callable(fn):
            try:
                stats[attr] = fn()
            except Exception:  # noqa: BLE001
                logger.debug("Pool metric %s unavailable for %s", attr, stats["pool_class"])
    return stats


@lru_cache(maxsize=1)
def get_session_factory() -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(get_engine(), expire_on_commit=False)


async def get_db_session() -> AsyncGenerator[AsyncSession, None]:
    session_factory = get_session_factory()
    async with session_factory() as session:
        yield session
