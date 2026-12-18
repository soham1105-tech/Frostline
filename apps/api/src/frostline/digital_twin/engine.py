"""Deterministic Winter Digital Twin simulation engine.

Operates strictly on in-memory clones of real operational data so database records
are never mutated. Every output is strictly labelled synthetic / is_simulated=true.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import Any

from frostline.core.provenance import DataProvenance
from frostline.digital_twin.schemas import (
    SettlementSimulationResult,
    SimulationScenarioRequest,
    SimulationTimestepMetric,
)
from frostline.geospatial.graph import analyze_district_connectivity
from frostline.geospatial.models import (
    MountainPass,
    OperationalStatus,
    RoadSegment,
    Settlement,
    SupplyDepot,
)
from frostline.isolation.engine import evaluate_settlement_isolation
from frostline.resources.engine import (
    classify_shortage_status,
    compute_daily_burn_rate,
    evaluate_settlement_survival,
)
from frostline.resources.models import (
    ResourceCategory,
    SettlementDemographics,
    SettlementInventory,
)
from frostline.weather.models import WeatherSnapshot


def _clone_pass(mp: MountainPass, closed_codes: set[str]) -> SimpleNamespace:
    status_val = (
        OperationalStatus.CLOSED.value if mp.code in closed_codes else mp.operational_status
    )
    return SimpleNamespace(
        code=mp.code,
        name=mp.name,
        elevation_m=mp.elevation_m,
        is_tunnel=mp.is_tunnel,
        operational_status=status_val,
    )


def _clone_road(seg: RoadSegment, closed_roads: set[str]) -> SimpleNamespace:
    status_val = (
        OperationalStatus.CLOSED.value if seg.code in closed_roads else seg.operational_status
    )
    return SimpleNamespace(
        code=seg.code,
        from_node_code=seg.from_node_code,
        to_node_code=seg.to_node_code,
        pass_code=seg.pass_code,
        length_km=float(seg.length_km),
        max_elevation_m=seg.max_elevation_m,
        operational_status=status_val,
    )


def _build_simulated_weather(
    settlement: Settlement,
    baseline_snap: WeatherSnapshot | None,
    req: SimulationScenarioRequest,
    now: datetime,
) -> SimpleNamespace:
    base_temp = float(baseline_snap.temperature_c) if baseline_snap else 0.0
    sim_temp = round(base_temp + req.temperature_delta_c, 2)
    base_snow_24 = (
        float(baseline_snap.next_24h_snowfall_cm or baseline_snap.snowfall_cm or 0.0)
        if baseline_snap
        else 0.0
    )
    sim_snow_24 = (
        float(req.snowfall_24h_cm_override)
        if req.snowfall_24h_cm_override is not None
        else base_snow_24
    )
    days = max(1, req.duration_hours // 24)
    sim_snow_72 = round(sim_snow_24 * min(3, days), 2)
    base_gusts = (
        float(baseline_snap.wind_gusts_kmh or baseline_snap.wind_speed_kmh or 0.0)
        if baseline_snap
        else 0.0
    )
    sim_gusts = (
        float(req.wind_gusts_kmh_override)
        if req.wind_gusts_kmh_override is not None
        else base_gusts
    )
    base_depth = float(baseline_snap.snow_depth_m or 0.0) if baseline_snap else 0.0
    sim_depth = round(base_depth + (sim_snow_24 * days) / 100.0, 2)
    base_freeze = (
        float(baseline_snap.freezing_level_m)
        if baseline_snap and baseline_snap.freezing_level_m is not None
        else float(settlement.elevation_m)
    )
    # Environmental lapse rate ~150m per 1°C temperature shift
    sim_freeze = round(max(500.0, base_freeze + req.temperature_delta_c * 150.0), 1)

    return SimpleNamespace(
        provenance=DataProvenance.SYNTHETIC.value,
        fetched_at=now,
        temperature_c=sim_temp,
        snowfall_cm=sim_snow_24,
        next_24h_snowfall_cm=sim_snow_24,
        next_72h_snowfall_cm=sim_snow_72,
        next_24h_min_temp_c=sim_temp,
        wind_speed_kmh=round(sim_gusts * 0.65, 2),
        wind_gusts_kmh=sim_gusts,
        snow_depth_m=sim_depth,
        freezing_level_m=sim_freeze,
    )


def compute_scenario_hash(
    *,
    req: SimulationScenarioRequest,
    baseline_fingerprint: dict[str, Any],
) -> str:
    canonical = {
        "parameters": req.model_dump(mode="json"),
        "baseline_fingerprint": baseline_fingerprint,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def run_winter_digital_twin(
    *,
    req: SimulationScenarioRequest,
    settlements: list[Settlement],
    passes: list[MountainPass],
    roads: list[RoadSegment],
    depots: list[SupplyDepot],
    weather_by_code: dict[str, WeatherSnapshot],
    demos_by_code: dict[str, SettlementDemographics],
    inv_by_settlement: dict[str, dict[str, SettlementInventory]],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Execute deterministic baseline vs. scenario winter storm simulation in memory."""
    ts = now or datetime.now(UTC)
    days = max(1, (req.duration_hours + 23) // 24)
    closed_passes = set(req.closed_pass_codes)
    closed_roads = set(req.closed_road_codes)

    prepos_map: dict[tuple[str, str], float] = {}
    for item in req.prepositioned_supplies:
        key = (item.settlement_code, item.category.value)
        prepos_map[key] = prepos_map.get(key, 0.0) + float(item.added_quantity)

    # 1. Baseline connectivity & assessments (read-only)
    base_conn = analyze_district_connectivity(
        district_code=req.district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
    )
    base_passes_map = {p.code: p for p in passes}
    base_access = {a.settlement_code: a for a in base_conn.settlement_access}

    # 2. Scenario cloned network (in-memory only)
    sim_passes = [_clone_pass(p, closed_passes) for p in passes]
    sim_roads = [_clone_road(r, closed_roads) for r in roads]
    sim_passes_map = {p.code: p for p in sim_passes}
    sim_conn = analyze_district_connectivity(
        district_code=req.district_code,
        settlements=settlements,
        passes=sim_passes,  # type: ignore[arg-type]
        road_segments=sim_roads,  # type: ignore[arg-type]
        depots=depots,
    )
    sim_access = {a.settlement_code: a for a in sim_conn.settlement_access}

    settlement_results: list[SettlementSimulationResult] = []
    newly_isolated: list[str] = []
    newly_critical_risk: list[str] = []
    newly_critical_shortage: list[str] = []
    baseline_fingerprint: dict[str, Any] = {
        "passes": sorted((p.code, p.operational_status) for p in passes),
        "roads": sorted((r.code, r.operational_status) for r in roads),
        "settlements": {},
    }

    for s in settlements:
        demo = demos_by_code.get(s.code)
        base_inv = inv_by_settlement.get(s.code, {})
        base_weather = weather_by_code.get(s.code)

        baseline_fingerprint["settlements"][s.code] = {
            "weather_temp": base_weather.temperature_c if base_weather else None,
            "population": demo.total_population if demo else None,
            "stock": sorted((k, float(v.quantity)) for k, v in base_inv.items()),
        }

        base_iso = evaluate_settlement_isolation(
            settlement=s,
            connectivity=base_conn,
            passes_by_code=base_passes_map,
            roads=roads,
            depots=depots,
            weather_snapshot=base_weather,
            demographics=demo,
            now=ts,
        )
        base_surv = evaluate_settlement_survival(
            settlement=s,
            demographics=demo,
            inventories_by_category=base_inv,
            weather_snapshot=base_weather,
            now=ts,
        )

        sim_weather = _build_simulated_weather(s, base_weather, req, ts)
        sim_iso = evaluate_settlement_isolation(
            settlement=s,
            connectivity=sim_conn,
            passes_by_code=sim_passes_map,  # type: ignore[arg-type]
            roads=sim_roads,  # type: ignore[arg-type]
            depots=depots,
            weather_snapshot=sim_weather,  # type: ignore[arg-type]
            demographics=demo,
            now=ts,
        )

        # Multi-day deterministic depletion across storm horizon
        timesteps: list[SimulationTimestepMetric] = []
        breach_hour: int | None = None
        end_min_dosr: float | None = None

        for day in range(1, days + 1):
            day_dosrs: list[float] = []
            crit_cats: list[str] = []
            if demo is not None:
                for cat in ResourceCategory:
                    inv = base_inv.get(cat.value)
                    added = prepos_map.get((s.code, cat.value), 0.0)
                    if inv is None and added <= 0.0:
                        continue
                    start_qty = (float(inv.quantity) if inv else 0.0) + added
                    burn, _, _ = compute_daily_burn_rate(
                        category=cat, demographics=demo, ambient_temp_c=sim_weather.temperature_c
                    )
                    remaining = max(0.0, start_qty - burn * day)
                    dosr = round(remaining / max(burn, 1e-6), 2)
                    day_dosrs.append(dosr)
                    if classify_shortage_status(dosr) == "critical":
                        crit_cats.append(cat.value)
                        if breach_hour is None:
                            breach_hour = day * 24

            min_day_dosr = min(day_dosrs) if day_dosrs else None
            end_min_dosr = min_day_dosr
            timesteps.append(
                SimulationTimestepMetric(
                    day=day,
                    hour=day * 24,
                    simulated_temp_c=sim_weather.temperature_c,
                    cumulative_snowfall_cm=round(sim_weather.next_24h_snowfall_cm * day, 2),
                    min_days_of_supply_remaining=min_day_dosr,
                    critical_categories=crit_cats,
                )
            )

        b_reach = base_access[s.code].reachable_from_any_depot
        s_reach = sim_access[s.code].reachable_from_any_depot
        if b_reach and not s_reach:
            newly_isolated.append(s.code)
        if base_iso.risk_band != "critical" and sim_iso.risk_band == "critical":
            newly_critical_risk.append(s.code)
        if (
            base_surv.min_days_of_supply is not None
            and base_surv.min_days_of_supply > 3.0
            and end_min_dosr is not None
            and end_min_dosr <= 3.0
        ):
            newly_critical_shortage.append(s.code)

        dosr_delta = (
            round(end_min_dosr - base_surv.min_days_of_supply, 2)
            if end_min_dosr is not None and base_surv.min_days_of_supply is not None
            else None
        )

        settlement_results.append(
            SettlementSimulationResult(
                settlement_code=s.code,
                settlement_name=s.name,
                valley=s.valley,
                baseline_risk_score=base_iso.risk_score,
                scenario_risk_score=sim_iso.risk_score,
                risk_score_delta=round(sim_iso.risk_score - base_iso.risk_score, 2),
                baseline_risk_band=base_iso.risk_band,
                scenario_risk_band=sim_iso.risk_band,
                baseline_reachable=b_reach,
                scenario_reachable=s_reach,
                baseline_min_days_of_supply=base_surv.min_days_of_supply,
                scenario_min_days_of_supply=end_min_dosr,
                min_days_of_supply_delta=dosr_delta,
                projected_critical_breach_hour=breach_hour,
                timesteps=timesteps,
            )
        )

    scenario_hash = compute_scenario_hash(req=req, baseline_fingerprint=baseline_fingerprint)
    mean_base_risk = round(
        sum(r.baseline_risk_score for r in settlement_results) / max(len(settlement_results), 1), 2
    )
    mean_sim_risk = round(
        sum(r.scenario_risk_score for r in settlement_results) / max(len(settlement_results), 1), 2
    )

    baseline_summary = {
        "connected_components": base_conn.connected_components,
        "isolated_settlements": base_conn.isolated_settlements,
        "mean_risk_score": mean_base_risk,
        "critical_risk_count": sum(
            1 for r in settlement_results if r.baseline_risk_band == "critical"
        ),
    }
    scenario_summary = {
        "connected_components": sim_conn.connected_components,
        "isolated_settlements": sim_conn.isolated_settlements,
        "closed_passes": sim_conn.closed_passes,
        "closed_segments": sim_conn.closed_segments,
        "mean_risk_score": mean_sim_risk,
        "critical_risk_count": sum(
            1 for r in settlement_results if r.scenario_risk_band == "critical"
        ),
    }
    diff_summary = {
        "newly_isolated_settlements": sorted(newly_isolated),
        "newly_critical_risk_settlements": sorted(newly_critical_risk),
        "newly_critical_shortage_settlements": sorted(newly_critical_shortage),
        "mean_risk_score_delta": round(mean_sim_risk - mean_base_risk, 2),
    }

    return {
        "scenario_hash": scenario_hash,
        "baseline_summary": baseline_summary,
        "scenario_summary": scenario_summary,
        "diff_summary": diff_summary,
        "settlement_results": [r.model_dump(mode="json") for r in settlement_results],
    }
