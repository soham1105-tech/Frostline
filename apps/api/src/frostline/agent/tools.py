"""Typed, read-only, role- and district-RBAC-enforced FROSTLINE tools for Strands Agents."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from strands import tool

from frostline.agent.guardrails import (
    ROLE_ALLOWED_TOOLS,
    assert_tool_permission,
    validate_code_identifier,
)
from frostline.agent.schemas import EvidenceRecord
from frostline.auth.dependencies import assert_district_scope
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import User
from frostline.digital_twin.engine import run_winter_digital_twin
from frostline.digital_twin.schemas import SimulationScenarioRequest
from frostline.geospatial.models import MountainPass, RoadSegment, Settlement, SupplyDepot
from frostline.intelligence.geospatial_risk import detect_blocked_roads_postgis
from frostline.intelligence.prioritisation import compute_prioritised_emergency_queue
from frostline.intelligence.routing import compute_settlement_evacuation_plan
from frostline.isolation.router import compute_district_isolation
from frostline.resources.engine import evaluate_settlement_survival
from frostline.resources.models import SettlementDemographics, SettlementInventory
from frostline.resources.router import _load_district_survival_context
from frostline.resources.staging import compute_district_priorities
from frostline.weather.service import (
    classify_freshness,
    get_latest_snapshot_map,
    to_snapshot_response,
)

# Canonical Phase 5 core tool list (preserved for backward compatibility in /agent/status)
AVAILABLE_TOOL_NAMES = [
    "get_village_status",
    "get_weather_risk",
    "get_resource_status",
    "rank_villages",
    "simulate_storm",
]

EXTENDED_INTELLIGENCE_TOOLS = [
    "get_evacuation_routes",
    "get_prioritised_incidents",
    "get_situation_brief",
]


class FrostlineToolContext:
    """Per-request scoped read-only tool executor with RBAC, budgets & evidence collection."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        actor: User,
        district_code: str,
        max_tool_calls: int | None = None,
    ) -> None:
        self.session = session
        self.actor = actor
        self.district_code = district_code
        self.max_tool_calls = max_tool_calls or get_settings().agent_max_tool_calls_per_turn
        self.collected_evidence: list[EvidenceRecord] = []
        self.tool_calls: list[str] = []

    def _begin_tool(self, tool_name: str) -> None:
        assert_tool_permission(self.actor.role_enum, tool_name)
        if len(self.tool_calls) >= self.max_tool_calls:
            raise AppError(
                code="tool_call_budget_exceeded",
                message=(
                    f"Tool call budget exceeded (max {self.max_tool_calls} tool calls per turn)."
                ),
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            )

    def _record(
        self,
        *,
        tool_name: str,
        provenance: DataProvenance,
        source_ref: str,
        summary: str,
        confidence: float | None = None,
        timestamp: datetime | None = None,
    ) -> None:
        self.tool_calls.append(tool_name)
        self.collected_evidence.append(
            EvidenceRecord(
                tool_name=tool_name,
                provenance=provenance,
                source_ref=source_ref,
                timestamp=timestamp or datetime.now(UTC),
                confidence=confidence,
                summary=summary,
            )
        )

    async def get_village_status(self, settlement_code: str) -> dict[str, Any]:
        """Return verified geography, deterministic isolation risk, and survival summary."""
        self._begin_tool("get_village_status")
        code = validate_code_identifier(settlement_code, field_name="settlement_code")
        settlement = await self.session.get(Settlement, code)
        if settlement is None:
            raise AppError(
                code="settlement_not_found",
                message=f"Settlement '{code}' not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        assert_district_scope(self.actor, settlement.district_code)

        iso_items, evaluated_at = await compute_district_isolation(
            self.session, settlement.district_code
        )
        iso = next(i for i in iso_items if i.settlement_code == code)

        demo = await self.session.get(SettlementDemographics, code)
        inv_rows = (
            (
                await self.session.execute(
                    select(SettlementInventory).where(SettlementInventory.settlement_code == code)
                )
            )
            .scalars()
            .all()
        )
        weather_map = await get_latest_snapshot_map(self.session, settlement.district_code)
        survival = evaluate_settlement_survival(
            settlement=settlement,
            demographics=demo,
            inventories_by_category={r.category: r for r in inv_rows},
            weather_snapshot=weather_map.get(code),
            now=evaluated_at,
        )

        self._record(
            tool_name="get_village_status",
            provenance=DataProvenance.ESTIMATED,
            source_ref=f"settlement:{code}",
            confidence=iso.confidence,
            timestamp=evaluated_at,
            summary=(
                f"{settlement.name} ({settlement.elevation_m}m): isolation risk "
                f"{iso.risk_score}/100 ({iso.risk_band}), survival={survival.overall_status}."
            ),
        )
        return {
            "settlement_code": settlement.code,
            "settlement_name": settlement.name,
            "district_code": settlement.district_code,
            "valley": settlement.valley,
            "elevation_m": settlement.elevation_m,
            "geography_provenance": settlement.provenance,
            "provenance": DataProvenance.ESTIMATED.value,
            "evaluated_at": evaluated_at.isoformat(),
            "isolation": iso.model_dump(mode="json"),
            "survival_summary": {
                "overall_status": survival.overall_status,
                "min_days_of_supply": survival.min_days_of_supply,
                "missing_inputs": survival.missing_inputs,
            },
        }

    async def get_weather_risk(
        self, district_code: str, settlement_code: str | None = None
    ) -> dict[str, Any]:
        """Return Open-Meteo model forecast snapshots and explicit freshness states."""
        self._begin_tool("get_weather_risk")
        d_code = validate_code_identifier(district_code, field_name="district_code")
        s_code = (
            validate_code_identifier(settlement_code, field_name="settlement_code")
            if settlement_code
            else None
        )
        assert_district_scope(self.actor, d_code)
        settings = get_settings()
        now = datetime.now(UTC)
        stmt = select(Settlement).where(Settlement.district_code == d_code)
        if s_code:
            stmt = stmt.where(Settlement.code == s_code)
        settlements = (
            (await self.session.execute(stmt.order_by(Settlement.code.asc()))).scalars().all()
        )
        latest_map = await get_latest_snapshot_map(self.session, d_code)

        items: list[dict[str, Any]] = []
        fresh_count = 0
        for s in settlements:
            snap = latest_map.get(s.code)
            freshness, age_min = classify_freshness(
                snap.fetched_at if snap else None,
                now=now,
                fresh_minutes=settings.weather_fresh_minutes,
                stale_minutes=settings.weather_stale_minutes,
            )
            if freshness.value == "fresh":
                fresh_count += 1
            items.append(
                {
                    "settlement_code": s.code,
                    "settlement_name": s.name,
                    "elevation_m": s.elevation_m,
                    "freshness_status": freshness.value,
                    "age_minutes": age_min,
                    "snapshot": to_snapshot_response(snap).model_dump(mode="json")
                    if snap
                    else None,
                }
            )

        self._record(
            tool_name="get_weather_risk",
            provenance=DataProvenance.LIVE,
            source_ref=f"open-meteo:{d_code}" + (f":{s_code}" if s_code else ""),
            timestamp=now,
            summary=(
                f"Checked Open-Meteo forecast freshness for {len(items)} settlement(s) "
                f"in {d_code} ({fresh_count} fresh)."
            ),
        )
        return {
            "district_code": d_code,
            "provenance": DataProvenance.LIVE.value,
            "observation_notice": "Open-Meteo outputs are model forecasts, not ground sensors.",
            "checked_at": now.isoformat(),
            "items": items,
        }

    async def get_resource_status(self, settlement_code: str) -> dict[str, Any]:
        """Return survival stockpile burn rates, Days of Supply Remaining, and missing inputs."""
        self._begin_tool("get_resource_status")
        code = validate_code_identifier(settlement_code, field_name="settlement_code")
        settlement = await self.session.get(Settlement, code)
        if settlement is None:
            raise AppError(
                code="settlement_not_found",
                message=f"Settlement '{code}' not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        assert_district_scope(self.actor, settlement.district_code)

        demo = await self.session.get(SettlementDemographics, code)
        inv_rows = (
            (
                await self.session.execute(
                    select(SettlementInventory).where(SettlementInventory.settlement_code == code)
                )
            )
            .scalars()
            .all()
        )
        weather_map = await get_latest_snapshot_map(self.session, settlement.district_code)
        surv = evaluate_settlement_survival(
            settlement=settlement,
            demographics=demo,
            inventories_by_category={r.category: r for r in inv_rows},
            weather_snapshot=weather_map.get(code),
        )
        self._record(
            tool_name="get_resource_status",
            provenance=DataProvenance.ESTIMATED,
            source_ref=f"resources:{code}",
            timestamp=surv.evaluated_at,
            summary=(
                f"{settlement.name} survival={surv.overall_status}, "
                f"min_days={surv.min_days_of_supply}, missing={len(surv.missing_inputs)}."
            ),
        )
        return surv.model_dump(mode="json")

    async def rank_villages(self, district_code: str, limit: int = 9) -> dict[str, Any]:
        """Rank settlements in a district by combined isolation, shortage, and vulnerability."""
        self._begin_tool("rank_villages")
        d_code = validate_code_identifier(district_code, field_name="district_code")
        assert_district_scope(self.actor, d_code)
        bounded_limit = max(1, min(limit, 50))
        _, demos, survival_by_code, now = await _load_district_survival_context(
            self.session, d_code
        )
        iso_items, _ = await compute_district_isolation(self.session, d_code)
        priorities = compute_district_priorities(
            district_code=d_code,
            isolation_by_code={i.settlement_code: i for i in iso_items},
            survival_by_code=survival_by_code,
            demographics_by_code=demos,
            now=now,
        )
        top_items = priorities.items[:bounded_limit]
        self._record(
            tool_name="rank_villages",
            provenance=DataProvenance.ESTIMATED,
            source_ref=f"priorities:{d_code}",
            timestamp=now,
            summary=(
                f"Ranked top {len(top_items)} settlements in {d_code}; "
                f"#1={top_items[0].settlement_name if top_items else 'none'}."
            ),
        )
        return {
            "district_code": d_code,
            "provenance": DataProvenance.ESTIMATED.value,
            "evaluated_at": now.isoformat(),
            "weights": priorities.weights,
            "items": [item.model_dump(mode="json") for item in top_items],
        }

    async def simulate_storm(
        self,
        *,
        district_code: str,
        duration_hours: int = 72,
        snowfall_24h_cm: float = 35.0,
        temperature_delta_c: float = -12.0,
        wind_gusts_kmh: float = 55.0,
        closed_pass_codes: list[str] | None = None,
        closed_road_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run a read-only synthetic Winter Digital Twin storm simulation (no DB mutations)."""
        self._begin_tool("simulate_storm")
        d_code = validate_code_identifier(district_code, field_name="district_code")
        assert_district_scope(self.actor, d_code)
        safe_passes = [
            validate_code_identifier(c, field_name="pass_code")
            for c in (closed_pass_codes or [])[:10]
        ]
        safe_roads = [
            validate_code_identifier(c, field_name="road_code")
            for c in (closed_road_codes or [])[:15]
        ]
        req = SimulationScenarioRequest(
            district_code=d_code,
            name="Agent On-Demand Storm Simulation",
            duration_hours=max(24, min(duration_hours, 168)),
            snowfall_24h_cm_override=max(0.0, min(snowfall_24h_cm, 200.0)),
            temperature_delta_c=max(-35.0, min(temperature_delta_c, 15.0)),
            wind_gusts_kmh_override=max(0.0, min(wind_gusts_kmh, 180.0)),
            closed_pass_codes=safe_passes,
            closed_road_codes=safe_roads,
        )

        settlements = list(
            (
                await self.session.execute(
                    select(Settlement)
                    .where(Settlement.district_code == d_code)
                    .order_by(Settlement.code.asc())
                )
            )
            .scalars()
            .all()
        )
        passes = list(
            (
                await self.session.execute(
                    select(MountainPass).where(MountainPass.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        roads = list(
            (
                await self.session.execute(
                    select(RoadSegment).where(RoadSegment.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        depots = list(
            (
                await self.session.execute(
                    select(SupplyDepot).where(SupplyDepot.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        demos = {
            d.settlement_code: d
            for d in (
                await self.session.execute(
                    select(SettlementDemographics).where(
                        SettlementDemographics.district_code == d_code
                    )
                )
            )
            .scalars()
            .all()
        }
        inv_rows = (
            (
                await self.session.execute(
                    select(SettlementInventory).where(SettlementInventory.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        inv_by_settlement: dict[str, dict[str, SettlementInventory]] = {}
        for row in inv_rows:
            inv_by_settlement.setdefault(row.settlement_code, {})[row.category] = row
        weather_by_code = await get_latest_snapshot_map(self.session, d_code)

        now = datetime.now(UTC)
        sim = run_winter_digital_twin(
            req=req,
            settlements=settlements,
            passes=passes,
            roads=roads,
            depots=depots,
            weather_by_code=weather_by_code,
            demos_by_code=demos,
            inv_by_settlement=inv_by_settlement,
            now=now,
        )
        newly_iso = sim["diff_summary"]["newly_isolated_settlements"]
        self._record(
            tool_name="simulate_storm",
            provenance=DataProvenance.SYNTHETIC,
            source_ref=f"digital_twin:{d_code}:{sim['scenario_hash'][:12]}",
            timestamp=now,
            summary=(
                f"Synthetic {req.duration_hours}h storm ({req.snowfall_24h_cm_override} cm/24h, "
                f"Δ{req.temperature_delta_c}°C): {len(newly_iso)} newly isolated settlement(s)."
            ),
        )
        return {
            "district_code": d_code,
            "provenance": DataProvenance.SYNTHETIC.value,
            "is_simulated": True,
            "simulated_at": now.isoformat(),
            **sim,
        }

    async def get_evacuation_routes(
        self,
        settlement_code: str,
        avoid_suspected_blockages: bool = False,
    ) -> dict[str, Any]:
        """Return deterministic primary & alternative evacuation corridors for a settlement."""
        self._begin_tool("get_evacuation_routes")
        code = validate_code_identifier(settlement_code, field_name="settlement_code")
        origin = await self.session.get(Settlement, code)
        if origin is None:
            raise AppError(
                code="settlement_not_found",
                message=f"Settlement '{code}' not found.",
                status_code=status.HTTP_404_NOT_FOUND,
            )
        assert_district_scope(self.actor, origin.district_code)
        d_code = origin.district_code

        settlements = list(
            (
                await self.session.execute(
                    select(Settlement).where(Settlement.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        passes = list(
            (
                await self.session.execute(
                    select(MountainPass).where(MountainPass.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        roads = list(
            (
                await self.session.execute(
                    select(RoadSegment).where(RoadSegment.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        depots = list(
            (
                await self.session.execute(
                    select(SupplyDepot).where(SupplyDepot.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        now = datetime.now(UTC)
        blocked = await detect_blocked_roads_postgis(
            self.session,
            district_code=d_code,
            settlements=settlements,
            passes=passes,
            road_segments=roads,
            depots=depots,
            now=now,
        )
        plan = compute_settlement_evacuation_plan(
            district_code=d_code,
            origin=origin,
            settlements=settlements,
            passes=passes,
            road_segments=roads,
            depots=depots,
            blocked_roads=blocked,
            avoid_suspected_blockages=avoid_suspected_blockages,
            now=now,
        )
        self._record(
            tool_name="get_evacuation_routes",
            provenance=DataProvenance.ESTIMATED,
            source_ref=f"evacuation:{code}",
            timestamp=now,
            summary=(
                f"Evaluated evacuation corridors for {origin.name}: "
                f"feasibility={plan.evacuation_feasibility}, "
                f"routes={1 + len(plan.alternative_routes) if plan.primary_route else 0}."
            ),
        )
        return plan.model_dump(mode="json")

    async def get_prioritised_incidents(self, district_code: str, limit: int = 8) -> dict[str, Any]:
        """Return deterministic P0-P3 ranked incidents across reports and visual clusters."""
        self._begin_tool("get_prioritised_incidents")
        d_code = validate_code_identifier(district_code, field_name="district_code")
        assert_district_scope(self.actor, d_code)
        bounded_limit = max(1, min(limit, 25))
        _, demos, survival_by_code, now = await _load_district_survival_context(
            self.session, d_code
        )
        settlements = list(
            (
                await self.session.execute(
                    select(Settlement).where(Settlement.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        passes = list(
            (
                await self.session.execute(
                    select(MountainPass).where(MountainPass.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        roads = list(
            (
                await self.session.execute(
                    select(RoadSegment).where(RoadSegment.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        depots = list(
            (
                await self.session.execute(
                    select(SupplyDepot).where(SupplyDepot.district_code == d_code)
                )
            )
            .scalars()
            .all()
        )
        weather_map = await get_latest_snapshot_map(self.session, d_code)
        queue = await compute_prioritised_emergency_queue(
            self.session,
            district_code=d_code,
            settlements=settlements,
            passes=passes,
            road_segments=roads,
            depots=depots,
            demographics_by_code=demos,
            weather_by_code=weather_map,
            survival_by_code=survival_by_code,
            now=now,
        )
        self._record(
            tool_name="get_prioritised_incidents",
            provenance=DataProvenance.ESTIMATED,
            source_ref=f"incidents:{d_code}",
            timestamp=now,
            summary=(
                f"Prioritised {queue.total_incidents} active incident(s) in {d_code} "
                f"(P0={queue.p0_count}, P1={queue.p1_count})."
            ),
        )
        data = queue.model_dump(mode="json")
        data["items"] = data["items"][:bounded_limit]
        return data

    async def get_situation_brief(self, district_code: str) -> dict[str, Any]:
        """Return compact verified + estimated district situation snapshot for briefing."""
        self._begin_tool("get_situation_brief")
        d_code = validate_code_identifier(district_code, field_name="district_code")
        assert_district_scope(self.actor, d_code)
        from frostline.agent.fallback import build_deterministic_situation_brief

        brief = await build_deterministic_situation_brief(
            self.session,
            district_code=d_code,
            fallback_reason=None,
        )
        self._record(
            tool_name="get_situation_brief",
            provenance=DataProvenance.ESTIMATED,
            source_ref=f"situation:{d_code}",
            timestamp=brief.generated_at,
            summary=(
                f"Loaded verified district situation snapshot for {d_code}: "
                f"{len(brief.facts_and_forecasts)} facts, "
                f"{len(brief.deterministic_estimates)} estimates."
            ),
        )
        return brief.model_dump(mode="json")


def build_strands_tools(ctx: FrostlineToolContext) -> list[Any]:
    """Bind ONLY the read-only tools authorized for the caller's role."""
    allowed = ROLE_ALLOWED_TOOLS.get(ctx.actor.role_enum, frozenset())

    @tool
    async def get_village_status(settlement_code: str) -> dict[str, Any]:
        """Get verified geography, winter isolation risk, and survival status for a settlement."""
        return await ctx.get_village_status(settlement_code)

    @tool
    async def get_weather_risk(
        district_code: str, settlement_code: str | None = None
    ) -> dict[str, Any]:
        """Get Open-Meteo model forecast weather and freshness status for a district/settlement."""
        return await ctx.get_weather_risk(district_code, settlement_code)

    @tool
    async def get_resource_status(settlement_code: str) -> dict[str, Any]:
        """Get food, water, heating fuel, and medicine stocks, burn rates, and days remaining."""
        return await ctx.get_resource_status(settlement_code)

    @tool
    async def rank_villages(district_code: str, limit: int = 9) -> dict[str, Any]:
        """Rank settlements in a district by isolation risk, shortages, and vulnerability."""
        return await ctx.rank_villages(district_code, limit=limit)

    @tool
    async def simulate_storm(
        district_code: str,
        duration_hours: int = 72,
        snowfall_24h_cm: float = 35.0,
        temperature_delta_c: float = -12.0,
        wind_gusts_kmh: float = 55.0,
        closed_pass_codes: list[str] | None = None,
        closed_road_codes: list[str] | None = None,
    ) -> dict[str, Any]:
        """Run a read-only synthetic Winter Digital Twin storm simulation without mutating data."""
        return await ctx.simulate_storm(
            district_code=district_code,
            duration_hours=duration_hours,
            snowfall_24h_cm=snowfall_24h_cm,
            temperature_delta_c=temperature_delta_c,
            wind_gusts_kmh=wind_gusts_kmh,
            closed_pass_codes=closed_pass_codes,
            closed_road_codes=closed_road_codes,
        )

    @tool
    async def get_evacuation_routes(
        settlement_code: str, avoid_suspected_blockages: bool = False
    ) -> dict[str, Any]:
        """Get deterministic primary and alternative evacuation corridors for a settlement."""
        return await ctx.get_evacuation_routes(
            settlement_code, avoid_suspected_blockages=avoid_suspected_blockages
        )

    @tool
    async def get_prioritised_incidents(district_code: str, limit: int = 8) -> dict[str, Any]:
        """Get deterministic P0-P3 ranked emergency reports and visual clusters."""
        return await ctx.get_prioritised_incidents(district_code, limit=limit)

    @tool
    async def get_situation_brief(district_code: str) -> dict[str, Any]:
        """Get consolidated verified facts, deterministic estimates, and gaps."""
        return await ctx.get_situation_brief(district_code)

    tool_registry = {
        "get_village_status": get_village_status,
        "get_weather_risk": get_weather_risk,
        "get_resource_status": get_resource_status,
        "rank_villages": rank_villages,
        "simulate_storm": simulate_storm,
        "get_evacuation_routes": get_evacuation_routes,
        "get_prioritised_incidents": get_prioritised_incidents,
        "get_situation_brief": get_situation_brief,
    }
    return [fn for name, fn in tool_registry.items() if name in allowed]
