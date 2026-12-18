"""TDD tests for canonical 4-role RBAC matrix and scope-based IDOR protection."""

from __future__ import annotations

import pytest
from httpx import AsyncClient

from frostline.db.models import User


@pytest.mark.asyncio
async def test_admin_users_endpoint_enforces_rbac_matrix(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    for denied_role in ("citizen", "field_responder", "commander"):
        resp = await client.get(
            "/api/v1/admin/users",
            headers=make_auth_headers(seeded_users[denied_role]),
        )
        assert resp.status_code == 403, f"{denied_role} must not access /admin/users"

    ok_resp = await client.get(
        "/api/v1/admin/users",
        headers=make_auth_headers(seeded_users["admin"]),
    )
    assert ok_resp.status_code == 200
    assert len(ok_resp.json()["items"]) == 5


@pytest.mark.asyncio
async def test_admin_can_update_user_role_and_district_scope(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    target = seeded_users["citizen"]

    # Non-admin denied
    denied = await client.patch(
        f"/api/v1/admin/users/{target.id}/role",
        json={"role": "field_responder", "district_code": "IN-HP-LS"},
        headers=make_auth_headers(seeded_users["commander"]),
    )
    assert denied.status_code == 403

    # Admin succeeds
    allowed = await client.patch(
        f"/api/v1/admin/users/{target.id}/role",
        json={"role": "field_responder", "district_code": "IN-HP-LS"},
        headers=make_auth_headers(seeded_users["admin"]),
    )
    assert allowed.status_code == 200
    assert allowed.json()["role"] == "field_responder"
    assert allowed.json()["district_code"] == "IN-HP-LS"


@pytest.mark.asyncio
async def test_idor_user_profile_isolation(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    citizen = seeded_users["citizen"]
    other = seeded_users["citizen_other"]

    # Self access allowed
    own = await client.get(
        f"/api/v1/users/{citizen.id}",
        headers=make_auth_headers(citizen),
    )
    assert own.status_code == 200
    assert own.json()["id"] == str(citizen.id)

    # Cross-user access denied for citizen
    idor = await client.get(
        f"/api/v1/users/{other.id}",
        headers=make_auth_headers(citizen),
    )
    assert idor.status_code == 403

    # Admin allowed
    admin_read = await client.get(
        f"/api/v1/users/{other.id}",
        headers=make_auth_headers(seeded_users["admin"]),
    )
    assert admin_read.status_code == 200


@pytest.mark.asyncio
async def test_district_scope_guard_blocks_out_of_scope_responder(
    client: AsyncClient, seeded_users: dict[str, User], make_auth_headers
) -> None:
    # Responder scoped to Lahaul-Spiti (IN-HP-LS) can access IN-HP-LS
    in_scope = await client.get(
        "/api/v1/districts/IN-HP-LS/access-check",
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert in_scope.status_code == 200
    assert in_scope.json()["district_code"] == "IN-HP-LS"

    # Same responder MUST be blocked from Chamoli (IN-UK-CH)
    out_of_scope = await client.get(
        "/api/v1/districts/IN-UK-CH/access-check",
        headers=make_auth_headers(seeded_users["field_responder"]),
    )
    assert out_of_scope.status_code == 403

    # Admin has global scope
    admin_check = await client.get(
        "/api/v1/districts/IN-UK-CH/access-check",
        headers=make_auth_headers(seeded_users["admin"]),
    )
    assert admin_check.status_code == 200
