"""TDD tests for Lahaul-Spiti geospatial catalog, PostGIS spatial queries, GeoJSON, and RBAC."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_lahaul_spiti_catalog_has_verified_settlements_passes_roads_and_depots(
    client: AsyncClient,
) -> None:
    s_resp = await client.get("/api/v1/geo/districts/IN-HP-LS/settlements")
    assert s_resp.status_code == 200
    settlements = s_resp.json()["items"]
    codes = {s["code"] for s in settlements}
    assert {"LS-KEYLONG", "LS-KAZA", "LS-UDAIPUR", "LS-SISSU", "LS-LOSAR", "LS-TABO"}.issubset(
        codes
    )
    for item in settlements:
        assert item["provenance"] == "verified"
        assert item["source"]
        assert 31.8 <= item["latitude"] <= 33.2
        assert 76.4 <= item["longitude"] <= 78.6
        assert item["elevation_m"] >= 2500

    p_resp = await client.get("/api/v1/geo/districts/IN-HP-LS/passes")
    assert p_resp.status_code == 200
    passes = p_resp.json()["items"]
    pass_codes = {p["code"] for p in passes}
    assert {"PASS-ROHTANG", "PASS-ATAL-NORTH", "PASS-KUNZUM", "PASS-BARALACHA"}.issubset(pass_codes)
    # Never invent road/pass conditions by default
    for p in passes:
        assert p["operational_status"] == "unknown"
        assert p["status_updated_at"] is None

    r_resp = await client.get("/api/v1/geo/districts/IN-HP-LS/roads")
    assert r_resp.status_code == 200
    roads = r_resp.json()["items"]
    assert len(roads) >= 10
    for seg in roads:
        assert seg["operational_status"] == "unknown"
        assert seg["length_km"] > 0

    d_resp = await client.get("/api/v1/geo/districts/IN-HP-LS/depots")
    assert d_resp.status_code == 200
    depots = d_resp.json()["items"]
    assert {d["code"] for d in depots} >= {"DEPOT-KEYLONG", "DEPOT-KAZA", "DEPOT-UDAIPUR"}


@pytest.mark.asyncio
async def test_postgis_nearby_spatial_query_returns_ordered_distances(
    client: AsyncClient,
) -> None:
    # Query within 30 km of Keylong (32.5708, 77.0317)
    resp = await client.get(
        "/api/v1/geo/settlements/nearby",
        params={"lat": 32.5708, "lon": 77.0317, "radius_km": 30},
    )
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) >= 3
    assert items[0]["code"] == "LS-KEYLONG"
    assert items[0]["distance_km"] < 0.2
    distances = [item["distance_km"] for item in items]
    assert distances == sorted(distances)
    assert all(d <= 30.0 for d in distances)

    # Validation rejects out-of-range coordinates or negative radius
    bad = await client.get(
        "/api/v1/geo/settlements/nearby",
        params={"lat": 95.0, "lon": 77.0, "radius_km": 10},
    )
    assert bad.status_code == 422


@pytest.mark.asyncio
async def test_district_geojson_feature_collection(client: AsyncClient) -> None:
    resp = await client.get("/api/v1/geo/districts/IN-HP-LS/network.geojson")
    assert resp.status_code == 200
    fc = resp.json()
    assert fc["type"] == "FeatureCollection"
    assert fc["metadata"]["district_code"] == "IN-HP-LS"
    layer_types = {f["properties"]["layer"] for f in fc["features"]}
    assert layer_types == {"settlement", "mountain_pass", "supply_depot", "road_segment"}
    geom_types = {f["geometry"]["type"] for f in fc["features"]}
    assert {"Point", "LineString"}.issubset(geom_types)


@pytest.mark.asyncio
async def test_pass_status_update_enforces_rbac_and_writes_audit_ledger(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    # Citizen cannot mutate official pass status
    denied = await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "BRO Lahaul-Spiti Highway Bulletin",
        },
        headers=make_auth_headers(seeded_users["citizen"]),
    )
    assert denied.status_code == 403

    # Field responder scoped to IN-HP-LS can update and it records provenance + audit entry
    allowed = await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "BRO Lahaul-Spiti Highway Bulletin",
        },
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert allowed.status_code == 200
    updated = allowed.json()
    assert updated["operational_status"] == "closed"
    assert updated["status_provenance"] == "verified"
    assert updated["status_updated_at"] is not None

    verify = await client.get(
        "/api/v1/audit/verify",
        headers=make_auth_headers(seeded_users["admin"]),
    )
    assert verify.status_code == 200
    assert verify.json()["valid"] is True
    assert verify.json()["records"] >= 1


@pytest.mark.asyncio
async def test_aws_open_data_dem_grid_returns_verified_himalayan_elevations(
    client: AsyncClient,
) -> None:
    res = await client.get("/api/v1/geo/districts/IN-HP-LS/dem-grid")
    assert res.status_code == 200
    body = res.json()
    assert body["district_code"] == "IN-HP-LS"
    assert body["provenance"] == "verified"
    assert "AWS" in body["source"]
    assert body["rows"] == 96
    assert body["cols"] == 144
    assert len(body["elevations_m"]) == 96 * 144
    # Real Lahaul-Spiti DEM spans deep valleys (<2000m) up to high Himalayan peaks (>6000m)
    assert body["min_elevation_m"] < 2000.0
    assert body["max_elevation_m"] > 6000.0
    assert len(body["sha256"]) == 64
