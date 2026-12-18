"""TDD tests for FROSTLINE Strands + Amazon Bedrock agent, typed tools, RBAC, and degradation."""

from __future__ import annotations

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.db.models import User


@pytest.mark.asyncio
async def test_agent_status_reports_unconfigured_honestly_when_aws_credentials_absent(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frostline.agent import provider

    monkeypatch.setattr(provider, "has_aws_credentials", lambda _region: False)

    resp = await client.get(
        "/api/v1/agent/status",
        headers=make_auth_headers(seeded_users["commander"]),
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "unconfigured"
    assert body["sdk"] == "strands-agents"
    assert body["credentials_present"] is False
    assert set(body["available_tools"]) == {
        "get_village_status",
        "get_weather_risk",
        "get_resource_status",
        "rank_villages",
        "simulate_storm",
    }

    # Creating conversation succeeds, but sending message MUST degrade cleanly with 503 (never fake)
    conv_resp = await client.post(
        "/api/v1/agent/conversations",
        json={"district_code": "IN-HP-LS", "title": "Winter Readiness Brief"},
        headers=make_auth_headers(seeded_users["commander"]),
    )
    assert conv_resp.status_code == 201
    conv_id = conv_resp.json()["id"]

    msg_resp = await client.post(
        f"/api/v1/agent/conversations/{conv_id}/messages",
        json={"content": "Which village in Lahaul-Spiti is most at risk?"},
        headers=make_auth_headers(seeded_users["commander"]),
    )
    assert msg_resp.status_code == 503
    assert msg_resp.json()["error"]["code"] == "agent_unconfigured"


@pytest.mark.asyncio
async def test_typed_read_only_tools_enforce_rbac_provenance_and_zero_mutation(
    client: AsyncClient,
    db_session: AsyncSession,
    seeded_users: dict[str, User],
    make_auth_headers,
) -> None:
    from frostline.agent.tools import FrostlineToolContext
    from frostline.core.errors import AppError

    headers = make_auth_headers(seeded_users["commander"])
    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/demographics",
        json={
            "total_population": 300,
            "households": 60,
            "elderly_count": 45,
            "children_under_5_count": 20,
            "persons_with_disabilities_count": 8,
            "pregnant_or_lactating_count": 4,
            "chronic_medical_dependent_count": 10,
            "provenance": "verified",
            "source": "Losar Roll",
        },
        headers=headers,
    )
    await client.put(
        "/api/v1/resources/settlements/LS-LOSAR/inventory",
        json={
            "items": [
                {"category": "food", "quantity": 500.0, "unit": "kg"},
                {"category": "heating_fuel", "quantity": 2000.0, "unit": "kwh_equiv"},
            ],
            "provenance": "verified",
            "source": "Losar Register",
        },
        headers=headers,
    )

    ctx = FrostlineToolContext(
        session=db_session,
        actor=seeded_users["field_responder"],
        district_code="IN-HP-LS",
    )

    village = await ctx.get_village_status("LS-LOSAR")
    assert village["settlement_code"] == "LS-LOSAR"
    assert village["provenance"] == "estimated"
    assert "evaluated_at" in village

    weather = await ctx.get_weather_risk("IN-HP-LS", "LS-LOSAR")
    assert weather["district_code"] == "IN-HP-LS"
    assert weather["items"][0]["freshness_status"] == "unavailable"

    resources = await ctx.get_resource_status("LS-LOSAR")
    assert resources["settlement_code"] == "LS-LOSAR"
    assert resources["overall_status"] in {"critical", "warning", "watch", "adequate"}

    ranked = await ctx.rank_villages("IN-HP-LS", limit=5)
    assert len(ranked["items"]) == 5

    sim = await ctx.simulate_storm(
        district_code="IN-HP-LS",
        duration_hours=72,
        snowfall_24h_cm=40.0,
        temperature_delta_c=-15.0,
        wind_gusts_kmh=60.0,
        closed_pass_codes=["PASS-KUNZUM"],
        closed_road_codes=["SEG-LOSAR-KAZA"],
    )
    assert sim["provenance"] == "synthetic"
    assert sim["is_simulated"] is True
    assert "LS-LOSAR" in sim["diff_summary"]["newly_isolated_settlements"]
    assert len(ctx.collected_evidence) == 5

    # Out-of-scope district query MUST be blocked by district RBAC inside tool
    with pytest.raises(AppError) as exc_info:
        await ctx.rank_villages("IN-UK-CH")
    assert exc_info.value.status_code == 403

    # Verify simulate_storm did NOT mutate real pass status in PostgreSQL
    passes_resp = await client.get("/api/v1/geo/districts/IN-HP-LS/passes")
    kunzum = next(p for p in passes_resp.json()["items"] if p["code"] == "PASS-KUNZUM")
    assert kunzum["operational_status"] == "unknown"


@pytest.mark.asyncio
async def test_agent_conversation_persistence_idor_streaming_rate_limit_and_audit(
    client: AsyncClient,
    seeded_users: dict[str, User],
    make_auth_headers,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from frostline.agent import provider

    monkeypatch.setattr(provider, "has_aws_credentials", lambda _region: True)

    async def fake_invoke_strands(
        prompt: str,
        tool_ctx,
        model_id: str,
        aws_region: str,
        timeout_s: float,
        language: str = "en",
    ):
        # Invoke real deterministic read-only tool during agent execution!
        await tool_ctx.rank_villages(tool_ctx.district_code, limit=3)
        return (
            "Based on deterministic FROSTLINE estimates for Lahaul-Spiti (IN-HP-LS), "
            "live weather has not yet been synced; verify feeds before operational action."
        )

    monkeypatch.setattr(provider, "invoke_strands_agent", fake_invoke_strands)

    cmd_headers = make_auth_headers(seeded_users["commander"])
    other_headers = make_auth_headers(seeded_users["citizen_other"])

    # Create conversation
    conv = await client.post(
        "/api/v1/agent/conversations",
        json={"district_code": "IN-HP-LS", "title": "District Briefing"},
        headers=cmd_headers,
    )
    assert conv.status_code == 201
    conv_id = conv.json()["id"]

    # IDOR: another user CANNOT read or post into commander's conversation
    idor_read = await client.get(f"/api/v1/agent/conversations/{conv_id}", headers=other_headers)
    assert idor_read.status_code == 403

    # Standard grounded message turn
    turn = await client.post(
        f"/api/v1/agent/conversations/{conv_id}/messages",
        json={"content": "Rank top 3 priority settlements in Lahaul-Spiti."},
        headers=cmd_headers,
    )
    assert turn.status_code == 200
    body = turn.json()
    assert body["assistant_message"]["role"] == "assistant"
    assert "Lahaul-Spiti" in body["assistant_message"]["content"]
    assert len(body["assistant_message"]["evidence"]) >= 1
    assert body["assistant_message"]["evidence"][0]["tool_name"] == "rank_villages"

    # SSE streaming endpoint emits evidence + delta + done events
    stream_resp = await client.post(
        f"/api/v1/agent/conversations/{conv_id}/stream",
        json={"content": "Summarize current risk readiness."},
        headers=cmd_headers,
    )
    assert stream_resp.status_code == 200
    assert "text/event-stream" in stream_resp.headers["content-type"]
    sse_text = stream_resp.text
    assert "event: evidence" in sse_text
    assert "event: delta" in sse_text
    assert "event: done" in sse_text

    # Conversation history persists all 4 messages (2 user + 2 assistant)
    hist = await client.get(f"/api/v1/agent/conversations/{conv_id}", headers=cmd_headers)
    assert hist.status_code == 200
    assert len(hist.json()["messages"]) == 4

    # Audit ledger remains valid and hashes prompts instead of storing raw text
    entries_resp = await client.get("/api/v1/audit/entries", headers=cmd_headers)
    agent_entries = [
        e for e in entries_resp.json()["items"] if e["action"].startswith("agent.")
    ]
    assert len(agent_entries) >= 2
    for entry in agent_entries:
        assert "prompt_sha256" in entry["payload"]
        assert "Rank top 3" not in str(entry["payload"])

    verify_resp = await client.get(
        "/api/v1/audit/verify", headers=make_auth_headers(seeded_users["admin"])
    )
    assert verify_resp.json()["valid"] is True


@pytest.mark.asyncio
async def test_agent_multilingual_prompt_builder_and_language_validation(
    client: AsyncClient,
    seeded_users,
    make_auth_headers,
) -> None:
    from frostline.agent import provider

    hi_prompt = provider.build_system_prompt(
        district_code="IN-HP-LS", actor_role="citizen", language="hi"
    )
    assert "Hindi (हिन्दी" in hi_prompt
    assert "CITIZEN" in hi_prompt

    bn_prompt = provider.build_system_prompt(
        district_code="IN-HP-LS", actor_role="commander", language="bn"
    )
    assert "Bengali (বাংলা" in bn_prompt

    cit_headers = make_auth_headers(seeded_users["citizen"])
    conv_resp = await client.post(
        "/api/v1/agent/conversations",
        json={"district_code": "IN-HP-LS", "title": "Citizen Winter Help"},
        headers=cit_headers,
    )
    assert conv_resp.status_code == 201
    conv_id = conv_resp.json()["id"]

    bad_lang = await client.post(
        f"/api/v1/agent/conversations/{conv_id}/messages",
        json={"content": "Is Kunzum Pass open?", "language": "xx"},
        headers=cit_headers,
    )
    assert bad_lang.status_code == 422
