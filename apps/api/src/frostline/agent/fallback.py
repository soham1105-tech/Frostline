"""Deterministic zero-LLM situation brief & fallback when Amazon Bedrock is unavailable."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from frostline.agent.schemas import (
    EvidenceRecord,
    GroundedStatement,
    SituationBriefResponse,
)
from frostline.core.config import get_settings
from frostline.core.provenance import DataProvenance
from frostline.intelligence.allocation import build_enhanced_resource_allocation
from frostline.intelligence.geospatial_risk import (
    compute_settlement_geospatial_risk_zones,
    detect_blocked_roads_postgis,
)
from frostline.intelligence.prioritisation import compute_prioritised_emergency_queue
from frostline.intelligence.router import _load_district_context
from frostline.weather.service import classify_freshness

BRIEF_ADVISORY_NOTICE = (
    "Evidence-grounded decision support only. Facts, model forecasts, and deterministic estimates "
    "are separated explicitly. Human incident command approval is mandatory before executing any "
    "evacuation, road closure, or supply dispatch."
)


async def build_deterministic_situation_brief(
    session: AsyncSession,
    *,
    district_code: str,
    focus_settlement_code: str | None = None,
    fallback_reason: str | None = None,
) -> SituationBriefResponse:
    """Assemble an honest, verified-data-only situation brief without calling Bedrock."""
    (
        now,
        settlements,
        passes,
        roads,
        depots,
        demographics_by_code,
        depot_inventories,
        weather_by_code,
        isolation_by_code,
        survival_by_code,
    ) = await _load_district_context(session, district_code)

    settings = get_settings()
    blocked_roads = await detect_blocked_roads_postgis(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        now=now,
    )
    prioritised = await compute_prioritised_emergency_queue(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        survival_by_code=survival_by_code,
        now=now,
    )
    risk_zones = await compute_settlement_geospatial_risk_zones(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        isolation_by_code=isolation_by_code,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        blocked_roads=blocked_roads,
        prioritised_incidents=prioritised.items,
        now=now,
    )
    allocations = build_enhanced_resource_allocation(
        district_code=district_code,
        target_days=10.0,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        depot_inventories=depot_inventories,
        isolation_by_code=isolation_by_code,
        survival_by_code=survival_by_code,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        blocked_roads=blocked_roads,
        prioritised_incidents=prioritised.items,
        now=now,
    )

    facts: list[GroundedStatement] = []
    estimates: list[GroundedStatement] = []
    missing: list[str] = []
    recs: list[str] = []
    evidence: list[EvidenceRecord] = []

    # 1. Verified pass & road status facts
    closed_passes = [p for p in passes if p.operational_status == "closed"]
    restricted_passes = [p for p in passes if p.operational_status == "restricted"]
    unknown_passes = [p for p in passes if p.operational_status == "unknown"]
    facts.append(
        GroundedStatement(
            category="verified_fact",
            provenance=DataProvenance.VERIFIED,
            source_ref=f"geo:passes:{district_code}",
            statement=(
                f"{len(closed_passes)}/{len(passes)} mountain passes officially closed"
                + (f" ({', '.join(p.code for p in closed_passes)})" if closed_passes else "")
                + f"; {len(restricted_passes)} restricted; "
                f"{len(unknown_passes)} unverified/unknown."
            ),
        )
    )
    if unknown_passes:
        missing.append(
            f"{len(unknown_passes)} mountain pass(es) have unverified ('unknown') status: "
            f"{', '.join(p.code for p in unknown_passes)}."
        )

    # 2. Live Open-Meteo model forecast freshness facts
    fresh_wx = 0
    stale_wx = 0
    unavail_wx = 0
    coldest: tuple[str, float] | None = None
    for s in settlements:
        snap = weather_by_code.get(s.code)
        freshness, _ = classify_freshness(
            snap.fetched_at if snap else None,
            now=now,
            fresh_minutes=settings.weather_fresh_minutes,
            stale_minutes=settings.weather_stale_minutes,
        )
        if freshness.value == "fresh":
            fresh_wx += 1
        elif freshness.value in {"stale", "expired"}:
            stale_wx += 1
        else:
            unavail_wx += 1
        if snap is not None:
            t_val = float(
                snap.next_24h_min_temp_c
                if snap.next_24h_min_temp_c is not None
                else snap.temperature_c
            )
            if coldest is None or t_val < coldest[1]:
                coldest = (s.name, t_val)

    if fresh_wx + stale_wx > 0:
        facts.append(
            GroundedStatement(
                category="live_forecast",
                provenance=DataProvenance.LIVE,
                source_ref=f"open-meteo:{district_code}",
                statement=(
                    f"Open-Meteo model forecast (not ground sensors): "
                    f"{fresh_wx}/{len(settlements)} fresh, {stale_wx} stale/expired"
                    + (f"; coldest forecast {coldest[0]} ({coldest[1]:.1f}°C)." if coldest else ".")
                ),
            )
        )
    if unavail_wx > 0:
        missing.append(
            f"Open-Meteo forecast not yet synced for {unavail_wx}/{len(settlements)} settlements."
        )
    if stale_wx > 0:
        missing.append(f"Open-Meteo forecast is stale/expired for {stale_wx} settlement(s).")

    # 3. Verified demographics coverage
    missing_demo = [s.code for s in settlements if s.code not in demographics_by_code]
    if demographics_by_code:
        total_v_pop = sum(d.total_population for d in demographics_by_code.values())
        total_v_vuln = sum(d.vulnerable_total for d in demographics_by_code.values())
        facts.append(
            GroundedStatement(
                category="verified_fact",
                provenance=DataProvenance.VERIFIED,
                source_ref=f"demographics:{district_code}",
                statement=(
                    f"Verified demographics recorded for {len(demographics_by_code)}/"
                    f"{len(settlements)} settlements ({total_v_pop} residents, "
                    f"{total_v_vuln} vulnerable)."
                ),
            )
        )
    if missing_demo:
        missing.append(
            f"Verified demographics unrecorded for {len(missing_demo)}/"
            f"{len(settlements)} settlements."
        )

    # 4. Deterministic estimates: top risk zones, suspected blockages, P0/P1 queue, allocations
    top_zones = risk_zones[:3]
    if focus_settlement_code:
        focused = [z for z in risk_zones if z.settlement_code == focus_settlement_code.upper()]
        if focused:
            top_zones = (
                focused
                + [z for z in top_zones if z.settlement_code != focused[0].settlement_code][:2]
            )

    for z in top_zones:
        estimates.append(
            GroundedStatement(
                category="deterministic_estimate",
                provenance=DataProvenance.ESTIMATED,
                source_ref=f"geospatial_risk:{z.settlement_code}",
                statement=(
                    f"{z.settlement_name} ({z.settlement_code}, {z.elevation_m}m): composite risk "
                    f"{z.composite_geospatial_risk_score}/100 ({z.risk_band}), evacuation="
                    f"{z.evacuation_feasibility}, drivers: {'; '.join(z.key_risk_drivers)}."
                ),
            )
        )
        evidence.append(
            EvidenceRecord(
                tool_name="get_situation_brief",
                provenance=DataProvenance.ESTIMATED,
                source_ref=f"geospatial_risk:{z.settlement_code}",
                timestamp=now,
                confidence=isolation_by_code[z.settlement_code].confidence,
                summary=(
                    f"{z.settlement_name}: risk {z.composite_geospatial_risk_score}/100, "
                    f"evacuation={z.evacuation_feasibility}."
                ),
            )
        )

    suspected = [b for b in blocked_roads if b.detection_state == "suspected_blocked_unverified"]
    if suspected:
        estimates.append(
            GroundedStatement(
                category="deterministic_estimate",
                provenance=DataProvenance.ESTIMATED,
                source_ref=f"blocked_roads:{district_code}",
                statement=(
                    f"{len(suspected)} corridor(s) have unverified citizen/visual blockage reports "
                    f"within 3 km ({', '.join(b.segment_code for b in suspected[:3])}); "
                    "official road status unchanged pending field verification."
                ),
            )
        )
        recs.append(
            f"Verify suspected unverified road blockages via Field Responders/BRO: "
            f"{', '.join(b.segment_name for b in suspected[:3])}."
        )

    if prioritised.items:
        top_inc = prioritised.items[0]
        estimates.append(
            GroundedStatement(
                category="deterministic_estimate",
                provenance=DataProvenance.ESTIMATED,
                source_ref=f"{top_inc.source_type}:{top_inc.source_id}",
                statement=(
                    f"Highest-ranked incident: "
                    f"[{top_inc.priority_tier} {top_inc.priority_score}/100] "
                    f"{top_inc.title} ({top_inc.verification_status}, confidence "
                    f"{round(top_inc.confidence * 100)}%)."
                ),
            )
        )
        recs.append(top_inc.recommended_action)
        evidence.append(
            EvidenceRecord(
                tool_name="get_prioritised_incidents",
                provenance=top_inc.provenance,
                source_ref=f"{top_inc.source_type}:{top_inc.source_id}",
                timestamp=top_inc.created_at,
                confidence=top_inc.confidence,
                summary=f"{top_inc.priority_tier}: {top_inc.title}",
            )
        )

    for alloc in allocations.items[:2]:
        recs.append(
            f"[{alloc.priority_tier} Staging Recommendation — Human Approval Required] "
            f"{alloc.settlement_name} ({alloc.category}): {alloc.action_note}"
        )

    if not recs:
        recs.append(
            "Sync Open-Meteo weather forecasts, record verified village stocks/demographics, "
            "and confirm mountain pass operational statuses before winter storms arrive."
        )

    top_name = top_zones[0].settlement_name if top_zones else district_code
    top_score = top_zones[0].composite_geospatial_risk_score if top_zones else 0.0
    exec_summary = (
        f"Deterministic Situation Brief ({district_code}): Highest-risk monitored settlement is "
        f"{top_name} ({top_score}/100). {len(closed_passes)} pass(es) officially closed, "
        f"{len(suspected)} suspected unverified blockage(s), "
        f"{prioritised.p0_count} P0 and {prioritised.p1_count} P1 emergency incident(s), "
        f"and {allocations.total_recommendations} resource staging recommendation(s) pending "
        "human commander approval."
    )

    return SituationBriefResponse(
        district_code=district_code,
        generated_at=now,
        generation_mode="deterministic_fallback",
        model_id=None,
        fallback_reason=fallback_reason,
        executive_summary=exec_summary,
        facts_and_forecasts=facts,
        deterministic_estimates=estimates,
        missing_or_stale_data=missing,
        commander_recommendations=recs,
        evidence=evidence,
        guardrails_triggered=[],
        requires_human_approval=True,
        advisory_notice=BRIEF_ADVISORY_NOTICE,
    )


def format_fallback_chat_reply(brief: SituationBriefResponse) -> str:
    """Render an honest deterministic fallback briefing for chat when explicitly opted in."""
    lines = [
        (
            "[Deterministic Fallback — Amazon Bedrock Unavailable: "
            f"{brief.fallback_reason or 'unconfigured'}]"
        ),
        "",
        brief.executive_summary,
        "",
        "Verified Facts & Forecasts:",
        *[f"- [{f.provenance.value}] {f.statement}" for f in brief.facts_and_forecasts],
        "",
        "Deterministic Estimates:",
        *[f"- [{e.provenance.value}] {e.statement}" for e in brief.deterministic_estimates[:4]],
    ]
    if brief.missing_or_stale_data:
        lines.extend(
            [
                "",
                "Missing / Stale Data:",
                *[f"- {m}" for m in brief.missing_or_stale_data[:4]],
            ]
        )
    lines.extend(
        [
            "",
            "Commander Recommendations (Human Approval Mandatory):",
            *[f"- {r}" for r in brief.commander_recommendations[:3]],
        ]
    )
    return "\n".join(lines)
