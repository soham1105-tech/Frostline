"""TDD tests for NetworkX road-network connectivity, articulation points, and pass closures."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_networkx_connectivity_identifies_cut_vertices_and_depot_distances(
    client: AsyncClient,
) -> None:
    resp = await client.get("/api/v1/geo/districts/IN-HP-LS/connectivity")
    assert resp.status_code == 200
    body = resp.json()
    assert body["district_code"] == "IN-HP-LS"
    assert body["provenance"] == "estimated"
    assert body["node_count"] >= 12
    assert body["edge_count"] >= 10
    assert body["connected_components"] == 1

    # Keylong and Kunzum Pass are structural single-point-of-failure cut vertices in Lahaul-Spiti
    cut_nodes = set(body["articulation_points"])
    assert "PASS-KUNZUM" in cut_nodes
    assert "LS-KEYLONG" in cut_nodes

    # Every settlement computes shortest-path distance to its nearest depot
    by_code = {s["settlement_code"]: s for s in body["settlement_access"]}
    assert by_code["LS-KEYLONG"]["nearest_depot_code"] == "DEPOT-KEYLONG"
    assert by_code["LS-KEYLONG"]["distance_to_depot_km"] == 0.0
    assert by_code["LS-LOSAR"]["reachable_from_any_depot"] is True
    assert by_code["LS-LOSAR"]["distance_to_depot_km"] > 0


@pytest.mark.asyncio
async def test_closing_kunzum_pass_splits_lahaul_and_spiti_corridors(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    # Close Kunzum Pass via verified responder update
    upd = await client.patch(
        "/api/v1/geo/passes/PASS-KUNZUM/status",
        json={
            "operational_status": "closed",
            "status_provenance": "verified",
            "status_source": "HP PWD Winter Pass Advisory",
        },
        headers=make_auth_headers(seeded_users["commander"]),
    )
    assert upd.status_code == 200

    resp = await client.get("/api/v1/geo/districts/IN-HP-LS/connectivity")
    assert resp.status_code == 200
    body = resp.json()
    # Closing Kunzum splits the Lahaul valley network from the Spiti valley network
    assert body["connected_components"] >= 2
    assert "PASS-KUNZUM" in body["closed_passes"]

    # Spiti settlements remain reachable locally from Kaza depot, while Lahaul uses Keylong depot
    by_code = {s["settlement_code"]: s for s in body["settlement_access"]}
    assert by_code["LS-LOSAR"]["nearest_depot_code"] == "DEPOT-KAZA"
    assert by_code["LS-SISSU"]["nearest_depot_code"] == "DEPOT-KEYLONG"
