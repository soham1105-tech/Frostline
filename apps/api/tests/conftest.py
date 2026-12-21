"""Pytest fixtures backed by real PostgreSQL + PostGIS."""

from __future__ import annotations

import os
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure test environment variables are present before importing app settings.
os.environ.setdefault("FROSTLINE_ENV", "test")
os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://frostline:frostline_dev_change_me@localhost:5439/frostline",
)
os.environ.setdefault(
    "DATABASE_URL_SYNC",
    "postgresql+psycopg://frostline:frostline_dev_change_me@localhost:5439/frostline",
)
os.environ.setdefault(
    "JWT_SECRET_KEY",
    "test-secret-key-at-least-thirty-two-bytes-long-frostline",
)

from frostline.core.config import get_settings
from frostline.db.models import District, Region, User, UserRole
from frostline.db.session import get_db_session
from frostline.main import create_app


@pytest_asyncio.fixture(scope="session")
async def test_engine():
    settings = get_settings()
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture(scope="function")
async def db_session(test_engine) -> AsyncGenerator[AsyncSession, None]:
    session_factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with session_factory() as session:
        # Clean mutable test tables while keeping seeded reference geography intact.
        await session.execute(
            text(
                "TRUNCATE TABLE processed_events, domain_outbox_events, "
                "visual_reports, visual_incident_clusters, "
                "community_messages, report_validations, community_reports, agent_messages, "
                "agent_conversations, action_status_history, operational_actions, "
                "operational_alerts, simulation_runs, isolation_assessments, "
                "inventory_transactions, depot_inventories, settlement_inventories, "
                "settlement_demographics, weather_snapshots, audit_ledger, "
                "refresh_tokens, users RESTART IDENTITY CASCADE"
            )
        )
        await session.execute(
            text(
                "UPDATE mountain_passes SET operational_status = 'unknown', "
                "status_provenance = NULL, status_source = NULL, status_updated_at = NULL"
            )
        )
        await session.execute(
            text(
                "UPDATE road_segments SET operational_status = 'unknown', "
                "status_provenance = NULL, status_source = NULL, status_updated_at = NULL"
            )
        )
        await session.commit()
        yield session


@pytest_asyncio.fixture(scope="function")
async def client(db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    from frostline.core.rate_limit import rate_limiter

    rate_limiter.reset()
    app = create_app()

    async def _override_db() -> AsyncGenerator[AsyncSession, None]:
        yield db_session

    app.dependency_overrides[get_db_session] = _override_db
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://testserver") as ac:
        yield ac


@pytest_asyncio.fixture(scope="function")
async def seeded_users(db_session: AsyncSession) -> dict[str, User]:
    """Create canonical users across all 4 RBAC roles with realistic Himalayan district scopes."""
    from frostline.core.security import hash_password

    # Ensure secondary district exists for cross-district IDOR testing
    hp = await db_session.get(Region, "IN-HP")
    assert hp is not None, "Initial migration must seed Himachal Pradesh (IN-HP)"
    ls = await db_session.get(District, "IN-HP-LS")
    assert ls is not None, "Initial migration must seed Lahaul-Spiti (IN-HP-LS)"

    uk = await db_session.get(Region, "IN-UK")
    if uk is None:
        uk = Region(
            code="IN-UK",
            name="Uttarakhand",
            country_code="IN",
            provenance="verified",
            source="Survey of India administrative reference",
        )
        db_session.add(uk)
        await db_session.flush()

    chamoli = await db_session.get(District, "IN-UK-CH")
    if chamoli is None:
        chamoli = District(
            code="IN-UK-CH",
            region_code="IN-UK",
            name="Chamoli",
            headquarters="Gopeshwar",
            min_elevation_m=600,
            max_elevation_m=7816,
            is_active=False,
            provenance="verified",
            source="Census of India / administrative reference",
        )
        db_session.add(chamoli)
        await db_session.flush()

    users = {
        "citizen": User(
            email="citizen@frostline.example",
            full_name="Tenzin Dorje",
            password_hash=hash_password("StrongPass!123"),
            role=UserRole.CITIZEN,
            district_code="IN-HP-LS",
        ),
        "citizen_other": User(
            email="citizen2@frostline.example",
            full_name="Sonam Angmo",
            password_hash=hash_password("StrongPass!123"),
            role=UserRole.CITIZEN,
            district_code="IN-HP-LS",
        ),
        "field_responder": User(
            email="responder@frostline.example",
            full_name="Rigzin Namgyal",
            password_hash=hash_password("StrongPass!123"),
            role=UserRole.FIELD_RESPONDER,
            district_code="IN-HP-LS",
        ),
        "commander": User(
            email="commander@frostline.example",
            full_name="Meera Thakur",
            password_hash=hash_password("StrongPass!123"),
            role=UserRole.COMMANDER,
            district_code="IN-HP-LS",
        ),
        "admin": User(
            email="admin@frostline.example",
            full_name="System Administrator",
            password_hash=hash_password("StrongPass!123"),
            role=UserRole.ADMIN,
            district_code=None,
        ),
    }
    db_session.add_all(users.values())
    await db_session.commit()
    for user in users.values():
        await db_session.refresh(user)
    return users


@pytest.fixture
def make_auth_headers():
    from frostline.core.security import create_access_token

    def _headers(user: User) -> dict[str, str]:
        token = create_access_token(
            subject=str(user.id),
            role=user.role_enum.value,
            district_code=user.district_code,
        )
        return {"Authorization": f"Bearer {token}"}

    return _headers
