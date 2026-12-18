"""TDD tests for health and PostGIS readiness endpoints."""

from __future__ import annotations

import pytest
from httpx import AsyncClient


@pytest.mark.asyncio
async def test_health_reports_operational_region(client: AsyncClient) -> None:
    response = await client.get("/api/v1/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["service"] == "frostline-api"
    assert body["operational_district"]["code"] == "IN-HP-LS"
    assert body["operational_district"]["name"] == "Lahaul-Spiti"
    assert body["operational_district"]["region"] == "Himachal Pradesh"


@pytest.mark.asyncio
async def test_readiness_verifies_postgres_and_postgis(client: AsyncClient) -> None:
    response = await client.get("/api/v1/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"]["database"]["status"] == "ok"
    assert body["checks"]["postgis"]["status"] == "ok"
    assert body["checks"]["postgis"]["version"]
