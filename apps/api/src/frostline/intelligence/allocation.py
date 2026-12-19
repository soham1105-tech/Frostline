"""Severity-, distance-, availability-, and urgency-weighted resource allocation recommender."""

from __future__ import annotations

from datetime import UTC, datetime

import networkx as nx

from frostline.core.provenance import DataProvenance
from frostline.geospatial.graph import build_road_graph
from frostline.geospatial.models import (
    MountainPass,
    RoadSegment,
    Settlement,
    SupplyDepot,
)
from frostline.intelligence.routing import estimate_segment_travel_minutes
from frostline.intelligence.schemas import (
    BlockedRoadDetectionItem,
    EnhancedResourceAllocationItem,
    EnhancedResourceAllocationResponse,
    IntelligenceFactor,
    PrioritisedEmergencyItem,
)
from frostline.isolation.schemas import SettlementIsolationResponse
from frostline.resources.models import (
    CATEGORY_CANONICAL_UNITS,
    DepotInventory,
    ResourceCategory,
    SettlementDemographics,
)
from frostline.resources.schemas import SettlementSurvivalResponse
from frostline.weather.models import WeatherSnapshot

ALLOCATION_METHODOLOGY_VERSION = "frostline-resource-allocation-v2.0"

ALLOCATION_WEIGHTS: dict[str, float] = {
    "supply_urgency": 0.35,
    "incident_severity": 0.25,
    "isolation_and_vulnerability": 0.25,
    "route_distance_efficiency": 0.15,
}

ALLOCATION_APPROVAL_NOTICE = (
    "Explainable resource allocation recommendation only; NOT an approved dispatch or requisition. "
    "Human incident commander approval is mandatory before releasing depot inventory."
)


def _clamp(val: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, val))


def _urgency_from_days(dosr: float | None) -> float:
    if dosr is None:
        return 35.0
    if dosr <= 3.0:
        return round(100.0 - (dosr / 3.0) * 15.0, 2)
    if dosr <= 7.0:
        return round(85.0 - ((dosr - 3.0) / 4.0) * 30.0, 2)
    if dosr <= 14.0:
        return round(55.0 - ((dosr - 7.0) / 7.0) * 35.0, 2)
    return 10.0


def build_enhanced_resource_allocation(
    *,
    district_code: str,
    target_days: float,
    settlements: list[Settlement],
    passes: list[MountainPass],
    road_segments: list[RoadSegment],
    depots: list[SupplyDepot],
    depot_inventories: list[DepotInventory],
    isolation_by_code: dict[str, SettlementIsolationResponse],
    survival_by_code: dict[str, SettlementSurvivalResponse],
    demographics_by_code: dict[str, SettlementDemographics],
    weather_by_code: dict[str, WeatherSnapshot],
    blocked_roads: list[BlockedRoadDetectionItem],
    prioritised_incidents: list[PrioritisedEmergencyItem],
    avoid_suspected_blockages: bool = False,
    now: datetime | None = None,
) -> EnhancedResourceAllocationResponse:
    """Allocate depot inventory by incident severity, supply urgency, isolation & route distance."""
    ts = now or datetime.now(UTC)

    suspected_codes = {
        b.segment_code for b in blocked_roads if b.detection_state == "suspected_blocked_unverified"
    }
    graph, _, _ = build_road_graph(
        settlements=settlements,
        passes=passes,
        road_segments=road_segments,
        exclude_segments=suspected_codes if avoid_suspected_blockages else set(),
    )

    # Active max incident priority per settlement
    max_incident_by_settlement: dict[str, float] = {}
    for inc in prioritised_incidents:
        if inc.nearest_settlement_code:
            prev = max_incident_by_settlement.get(inc.nearest_settlement_code, 0.0)
            if inc.priority_score > prev:
                max_incident_by_settlement[inc.nearest_settlement_code] = inc.priority_score

    remaining_stock: dict[tuple[str, str], float] = {
        (inv.depot_code, inv.category): float(inv.quantity) for inv in depot_inventories
    }
    settlement_by_code = {s.code: s for s in settlements}

    # Build candidate demand rows sorted by urgency + incident severity + isolation
    demand_rows: list[tuple[float, Settlement, object, float, float, float]] = []
    for code, surv in survival_by_code.items():
        s = settlement_by_code[code]
        iso = isolation_by_code[code]
        demo = demographics_by_code.get(code)
        inc_boost = max_incident_by_settlement.get(code, 0.0)

        vuln_pts = 0.0
        if demo is not None:
            vuln_ratio = demo.vulnerable_total / max(demo.total_population, 1)
            vuln_pts = _clamp((vuln_ratio / 0.50) * 100.0)
        iso_vuln = round(0.60 * iso.risk_score + 0.40 * vuln_pts, 2)

        for cat_eval in surv.categories:
            if cat_eval.daily_burn_rate is None or cat_eval.current_quantity is None:
                continue
            deficit = round(
                max(0.0, cat_eval.daily_burn_rate * target_days - cat_eval.current_quantity), 2
            )
            if deficit <= 0.0:
                continue
            urg_pts = _urgency_from_days(cat_eval.days_of_supply_remaining)
            pre_score = (
                ALLOCATION_WEIGHTS["supply_urgency"] * urg_pts
                + ALLOCATION_WEIGHTS["incident_severity"] * inc_boost
                + ALLOCATION_WEIGHTS["isolation_and_vulnerability"] * iso_vuln
            )
            demand_rows.append((pre_score, s, cat_eval, deficit, urg_pts, iso_vuln))

    demand_rows.sort(key=lambda row: (-row[0], row[1].code, row[2].category.value))

    items: list[EnhancedResourceAllocationItem] = []

    for _, settlement, cat_eval, deficit, urg_pts, iso_vuln in demand_rows:
        cat_value = cat_eval.category.value
        unit = CATEGORY_CANONICAL_UNITS[ResourceCategory(cat_eval.category)]
        inc_boost = max_incident_by_settlement.get(settlement.code, 0.0)
        wx = weather_by_code.get(settlement.code)
        heavy_snow = bool(wx and (wx.next_24h_snowfall_cm or 0.0) >= 10.0)

        # Rank all reachable depots holding stock by distance + availability
        reachable_depots: list[
            tuple[float, float, SupplyDepot, list[str], list[str], float, bool]
        ] = []
        for depot in depots:
            avail = remaining_stock.get((depot.code, cat_value), 0.0)
            if avail <= 0.0:
                continue
            if settlement.code not in graph or depot.settlement_code not in graph:
                continue
            if depot.settlement_code == settlement.code:
                reachable_depots.append((0.0, 0.0, depot, [settlement.code], [], avail, False))
                continue
            try:
                path = nx.shortest_path(
                    graph, depot.settlement_code, settlement.code, weight="weight"
                )
                dist_km = 0.0
                eta_min = 0.0
                seg_codes: list[str] = []
                used_restricted = False
                for u, v in zip(path[:-1], path[1:], strict=False):
                    edge = graph[u][v]
                    seg_codes.append(str(edge["segment_code"]))
                    l_km = float(edge["length_km"])
                    dist_km += l_km
                    op_status = str(edge["operational_status"])
                    if op_status == "restricted":
                        used_restricted = True
                    eta_min += estimate_segment_travel_minutes(
                        length_km=l_km,
                        operational_status=op_status,
                        max_elevation_m=int(edge.get("max_elevation_m", settlement.elevation_m)),
                        heavy_snow_advisory=heavy_snow,
                    )
                reachable_depots.append(
                    (
                        round(dist_km, 2),
                        round(eta_min, 1),
                        depot,
                        path,
                        seg_codes,
                        avail,
                        used_restricted,
                    )
                )
            except nx.NetworkXNoPath:
                continue

        reachable_depots.sort(key=lambda r: (r[0], -r[5], r[2].code))

        if not reachable_depots:
            dist_eff = 0.0
            factors = [
                IntelligenceFactor(
                    factor="supply_urgency",
                    weight=ALLOCATION_WEIGHTS["supply_urgency"],
                    raw_score_0_100=urg_pts,
                    weighted_contribution=round(urg_pts * ALLOCATION_WEIGHTS["supply_urgency"], 2),
                    data_available=True,
                    explanation=(
                        f"Days remaining: {cat_eval.days_of_supply_remaining}d; "
                        f"deficit {deficit} {unit}."
                    ),
                ),
                IntelligenceFactor(
                    factor="incident_severity",
                    weight=ALLOCATION_WEIGHTS["incident_severity"],
                    raw_score_0_100=inc_boost,
                    weighted_contribution=round(
                        inc_boost * ALLOCATION_WEIGHTS["incident_severity"], 2
                    ),
                    data_available=inc_boost > 0.0,
                    explanation=(
                        f"Max active incident priority near settlement: {inc_boost:.1f}/100."
                        if inc_boost > 0.0
                        else "No active high-severity incidents near settlement."
                    ),
                ),
                IntelligenceFactor(
                    factor="isolation_and_vulnerability",
                    weight=ALLOCATION_WEIGHTS["isolation_and_vulnerability"],
                    raw_score_0_100=iso_vuln,
                    weighted_contribution=round(
                        iso_vuln * ALLOCATION_WEIGHTS["isolation_and_vulnerability"], 2
                    ),
                    data_available=True,
                    explanation=f"Combined isolation & vulnerability pressure: {iso_vuln:.1f}/100.",
                ),
                IntelligenceFactor(
                    factor="route_distance_efficiency",
                    weight=ALLOCATION_WEIGHTS["route_distance_efficiency"],
                    raw_score_0_100=dist_eff,
                    weighted_contribution=0.0,
                    data_available=False,
                    explanation="No passable ground depot with available stock.",
                ),
            ]
            total_score = round(_clamp(sum(f.weighted_contribution for f in factors)), 2)
            tier = "P0" if total_score >= 70.0 else "P1" if total_score >= 50.0 else "P2"
            items.append(
                EnhancedResourceAllocationItem(
                    rank=0,
                    settlement_code=settlement.code,
                    settlement_name=settlement.name,
                    valley=settlement.valley,
                    category=cat_value,
                    unit=unit,
                    allocation_urgency_score=total_score,
                    priority_tier=tier,  # type: ignore[arg-type]
                    deficit_quantity=deficit,
                    recommended_quantity=0.0,
                    unmet_quantity=deficit,
                    source_depot_code=None,
                    source_depot_name=None,
                    dispatch_mode=(
                        "airlift_review_required"
                        if (cat_eval.days_of_supply_remaining or 99.0) <= 3.0
                        else "clearance_then_convoy"
                    ),
                    route_passable=False,
                    route_distance_km=None,
                    estimated_travel_minutes=None,
                    route_nodes=[],
                    route_segments=[],
                    active_incident_severity_boost=inc_boost,
                    score_factors=factors,
                    action_note=(
                        "No passable depot with available inventory; BRO road clearance, "
                        "inter-district replenishment, or rotary-wing airlift review required."
                    ),
                )
            )
            continue

        # Allocate across best reachable depot (and fallback secondary depot if partial)
        remaining_need = deficit
        for dist_km, eta_min, depot, path, seg_codes, _, used_restricted in reachable_depots:
            if remaining_need <= 0.0:
                break
            stock_key = (depot.code, cat_value)
            avail_now = remaining_stock.get(stock_key, 0.0)
            if avail_now <= 0.0:
                continue
            alloc = round(min(remaining_need, avail_now), 2)
            remaining_stock[stock_key] = round(avail_now - alloc, 2)
            remaining_need = round(max(0.0, remaining_need - alloc), 2)

            dist_eff = round(_clamp(100.0 - (dist_km / 140.0) * 100.0, 10.0, 100.0), 2)
            factors = [
                IntelligenceFactor(
                    factor="supply_urgency",
                    weight=ALLOCATION_WEIGHTS["supply_urgency"],
                    raw_score_0_100=urg_pts,
                    weighted_contribution=round(urg_pts * ALLOCATION_WEIGHTS["supply_urgency"], 2),
                    data_available=True,
                    explanation=(
                        f"Days remaining: {cat_eval.days_of_supply_remaining}d; "
                        f"deficit {deficit} {unit}."
                    ),
                ),
                IntelligenceFactor(
                    factor="incident_severity",
                    weight=ALLOCATION_WEIGHTS["incident_severity"],
                    raw_score_0_100=inc_boost,
                    weighted_contribution=round(
                        inc_boost * ALLOCATION_WEIGHTS["incident_severity"], 2
                    ),
                    data_available=inc_boost > 0.0,
                    explanation=(
                        f"Active incident boost near {settlement.name}: {inc_boost:.1f}/100."
                        if inc_boost > 0.0
                        else "No active high-severity incidents near settlement."
                    ),
                ),
                IntelligenceFactor(
                    factor="isolation_and_vulnerability",
                    weight=ALLOCATION_WEIGHTS["isolation_and_vulnerability"],
                    raw_score_0_100=iso_vuln,
                    weighted_contribution=round(
                        iso_vuln * ALLOCATION_WEIGHTS["isolation_and_vulnerability"], 2
                    ),
                    data_available=True,
                    explanation=f"Combined isolation & vulnerability pressure: {iso_vuln:.1f}/100.",
                ),
                IntelligenceFactor(
                    factor="route_distance_efficiency",
                    weight=ALLOCATION_WEIGHTS["route_distance_efficiency"],
                    raw_score_0_100=dist_eff,
                    weighted_contribution=round(
                        dist_eff * ALLOCATION_WEIGHTS["route_distance_efficiency"], 2
                    ),
                    data_available=True,
                    explanation=f"{dist_km} km (~{eta_min} min est.) from {depot.name}.",
                ),
            ]
            total_score = round(_clamp(sum(f.weighted_contribution for f in factors)), 2)
            tier = (
                "P0"
                if total_score >= 75.0
                else "P1"
                if total_score >= 55.0
                else "P2"
                if total_score >= 35.0
                else "P3"
            )
            dispatch_mode = (
                "detour_convoy"
                if (used_restricted or avoid_suspected_blockages)
                else "ground_convoy"
            )
            items.append(
                EnhancedResourceAllocationItem(
                    rank=0,
                    settlement_code=settlement.code,
                    settlement_name=settlement.name,
                    valley=settlement.valley,
                    category=cat_value,
                    unit=unit,
                    allocation_urgency_score=total_score,
                    priority_tier=tier,  # type: ignore[arg-type]
                    deficit_quantity=deficit,
                    recommended_quantity=alloc,
                    unmet_quantity=remaining_need,
                    source_depot_code=depot.code,
                    source_depot_name=depot.name,
                    dispatch_mode=dispatch_mode,  # type: ignore[arg-type]
                    route_passable=True,
                    route_distance_km=dist_km,
                    estimated_travel_minutes=eta_min,
                    route_nodes=path,
                    route_segments=seg_codes,
                    active_incident_severity_boost=inc_boost,
                    score_factors=factors,
                    action_note=(
                        f"Stage {alloc} {unit} from {depot.name} ({dist_km} km, ~{eta_min}m); "
                        "pending human commander approval."
                        if remaining_need == 0.0
                        else (
                            f"Partial staging {alloc} {unit} from {depot.name}; "
                            f"{remaining_need} {unit} still unmet."
                        )
                    ),
                )
            )

    items.sort(
        key=lambda item: (-item.allocation_urgency_score, item.settlement_code, item.category)
    )
    for idx, item in enumerate(items, start=1):
        item.rank = idx

    unmet_critical = sum(
        1 for i in items if i.unmet_quantity > 0.0 and i.priority_tier in {"P0", "P1"}
    )

    return EnhancedResourceAllocationResponse(
        district_code=district_code,
        methodology_version=ALLOCATION_METHODOLOGY_VERSION,
        target_days_coverage=target_days,
        avoid_suspected_blockages=avoid_suspected_blockages,
        evaluated_at=ts,
        weights=ALLOCATION_WEIGHTS,
        decision_status="recommendation_only",
        requires_human_approval=True,
        advisory_notice=ALLOCATION_APPROVAL_NOTICE,
        provenance=DataProvenance.ESTIMATED,
        total_recommendations=len(items),
        unmet_critical_count=unmet_critical,
        items=items,
    )
