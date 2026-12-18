"""Vulnerability prioritization and connectivity-aware depot staging recommender.

Allocation structure adapted from MIT-licensed
Hirakhyzer/disaster-response-intelligence-platform (resources.py / routes.py)
with explicit human-command approval boundary.
"""

from __future__ import annotations

from datetime import UTC, datetime

import networkx as nx

from frostline.core.provenance import DataProvenance
from frostline.geospatial.graph import build_road_graph
from frostline.geospatial.models import MountainPass, RoadSegment, Settlement, SupplyDepot
from frostline.isolation.schemas import SettlementIsolationResponse
from frostline.resources.models import (
    CATEGORY_CANONICAL_UNITS,
    DepotInventory,
    ResourceCategory,
    SettlementDemographics,
)
from frostline.resources.schemas import (
    DepotStagingPlanResponse,
    DistrictPrioritiesResponse,
    SettlementPriorityItem,
    SettlementSurvivalResponse,
    StagingRecommendationItem,
)

PRIORITY_WEIGHTS: dict[str, float] = {
    "isolation_risk": 0.40,
    "shortage_urgency": 0.35,
    "vulnerability_exposure": 0.25,
}

HUMAN_APPROVAL_NOTICE = (
    "Deterministic planning recommendation only; NOT an official dispatch, requisition, "
    "or road-clearance order. All deployments require human incident command approval."
)


def _shortage_urgency_score(min_days: float | None) -> float:
    if min_days is None:
        return 0.0
    if min_days <= 3.0:
        return round(100.0 - (min_days / 3.0) * 15.0, 2)  # 85..100
    if min_days <= 7.0:
        return round(85.0 - ((min_days - 3.0) / 4.0) * 30.0, 2)  # 55..85
    if min_days <= 14.0:
        return round(55.0 - ((min_days - 7.0) / 7.0) * 35.0, 2)  # 20..55
    return round(max(0.0, 20.0 - (min_days - 14.0)), 2)


def compute_district_priorities(
    *,
    district_code: str,
    isolation_by_code: dict[str, SettlementIsolationResponse],
    survival_by_code: dict[str, SettlementSurvivalResponse],
    demographics_by_code: dict[str, SettlementDemographics],
    now: datetime | None = None,
) -> DistrictPrioritiesResponse:
    ts = now or datetime.now(UTC)
    raw_items: list[SettlementPriorityItem] = []

    for code, iso in isolation_by_code.items():
        surv = survival_by_code[code]
        demo = demographics_by_code.get(code)

        shortage_score = _shortage_urgency_score(surv.min_days_of_supply)
        vuln_score = 0.0
        vuln_breakdown: dict[str, int] | None = None
        if demo is not None:
            vuln_ratio = demo.vulnerable_total / max(demo.total_population, 1)
            vuln_score = round(min(100.0, (vuln_ratio / 0.50) * 100.0), 2)
            vuln_breakdown = {
                "elderly": demo.elderly_count,
                "children_under_5": demo.children_under_5_count,
                "persons_with_disabilities": demo.persons_with_disabilities_count,
                "pregnant_or_lactating": demo.pregnant_or_lactating_count,
                "chronic_medical_dependent": demo.chronic_medical_dependent_count,
            }

        priority = round(
            PRIORITY_WEIGHTS["isolation_risk"] * iso.risk_score
            + PRIORITY_WEIGHTS["shortage_urgency"] * shortage_score
            + PRIORITY_WEIGHTS["vulnerability_exposure"] * vuln_score,
            2,
        )

        limitations = sorted(set(iso.data_limitations + surv.data_limitations))
        raw_items.append(
            SettlementPriorityItem(
                rank=0,
                settlement_code=code,
                settlement_name=iso.settlement_name,
                valley=iso.valley,
                priority_score=priority,
                isolation_risk_score=iso.risk_score,
                min_days_of_supply=surv.min_days_of_supply,
                overall_survival_status=surv.overall_status,
                total_population=demo.total_population if demo else None,
                vulnerable_population_count=demo.vulnerable_total if demo else None,
                vulnerable_breakdown=vuln_breakdown,
                priority_factors={
                    "isolation_risk_weighted": round(
                        PRIORITY_WEIGHTS["isolation_risk"] * iso.risk_score, 2
                    ),
                    "shortage_urgency_weighted": round(
                        PRIORITY_WEIGHTS["shortage_urgency"] * shortage_score, 2
                    ),
                    "vulnerability_exposure_weighted": round(
                        PRIORITY_WEIGHTS["vulnerability_exposure"] * vuln_score, 2
                    ),
                },
                data_limitations=limitations,
                provenance=DataProvenance.ESTIMATED,
            )
        )

    raw_items.sort(key=lambda item: (-item.priority_score, item.settlement_code))
    for idx, item in enumerate(raw_items, start=1):
        item.rank = idx

    return DistrictPrioritiesResponse(
        district_code=district_code,
        evaluated_at=ts,
        weights=PRIORITY_WEIGHTS,
        items=raw_items,
    )


def build_depot_staging_plan(
    *,
    district_code: str,
    target_days: float,
    priorities: DistrictPrioritiesResponse,
    survival_by_code: dict[str, SettlementSurvivalResponse],
    settlements: list[Settlement],
    passes: list[MountainPass],
    roads: list[RoadSegment],
    depots: list[SupplyDepot],
    depot_inventories: list[DepotInventory],
    now: datetime | None = None,
) -> DepotStagingPlanResponse:
    ts = now or datetime.now(UTC)
    graph, closed_passes, _ = build_road_graph(
        settlements=settlements, passes=passes, road_segments=roads
    )

    # Track remaining depot stock during deterministic allocation to prevent double-booking
    remaining_stock: dict[tuple[str, str], float] = {
        (inv.depot_code, inv.category): float(inv.quantity) for inv in depot_inventories
    }
    depot_by_code = {d.code: d for d in depots}

    recommendations: list[StagingRecommendationItem] = []

    for prio in priorities.items:
        surv = survival_by_code[prio.settlement_code]
        for cat_eval in surv.categories:
            if cat_eval.daily_burn_rate is None or cat_eval.current_quantity is None:
                continue
            target_qty = cat_eval.daily_burn_rate * target_days
            deficit = round(max(0.0, target_qty - cat_eval.current_quantity), 2)
            if deficit <= 0.0:
                continue

            # Find shortest passable route from any depot holding stock in this category
            best_depot: SupplyDepot | None = None
            best_dist: float | None = None
            best_path: list[str] = []

            for depot in depots:
                avail = remaining_stock.get((depot.code, cat_eval.category.value), 0.0)
                if avail <= 0.0:
                    continue
                if prio.settlement_code not in graph or depot.settlement_code not in graph:
                    continue
                if depot.settlement_code == prio.settlement_code:
                    best_depot = depot
                    best_dist = 0.0
                    best_path = [prio.settlement_code]
                    break
                try:
                    path = nx.shortest_path(
                        graph, depot.settlement_code, prio.settlement_code, weight="weight"
                    )
                    dist = round(
                        sum(
                            graph[u][v]["length_km"]
                            for u, v in zip(path[:-1], path[1:], strict=False)
                        ),
                        2,
                    )
                    if best_dist is None or dist < best_dist:
                        best_depot = depot
                        best_dist = dist
                        best_path = path
                except nx.NetworkXNoPath:
                    continue

            unit = CATEGORY_CANONICAL_UNITS[ResourceCategory(cat_eval.category)]

            if best_depot is None:
                recommendations.append(
                    StagingRecommendationItem(
                        settlement_code=prio.settlement_code,
                        settlement_name=prio.settlement_name,
                        priority_score=prio.priority_score,
                        category=cat_eval.category,
                        unit=unit,
                        deficit_quantity=deficit,
                        recommended_quantity=0.0,
                        unmet_quantity=deficit,
                        source_depot_code=None,
                        source_depot_name=None,
                        route_passable=False,
                        route_distance_km=None,
                        route_nodes=[],
                        action_note=(
                            "No passable depot with available inventory; pass clearance, "
                            "inter-district transfer, or rotary-wing airlift review required."
                        ),
                    )
                )
                continue

            stock_key = (best_depot.code, cat_eval.category.value)
            alloc = round(min(deficit, remaining_stock[stock_key]), 2)
            remaining_stock[stock_key] = round(remaining_stock[stock_key] - alloc, 2)
            unmet = round(max(0.0, deficit - alloc), 2)

            recommendations.append(
                StagingRecommendationItem(
                    settlement_code=prio.settlement_code,
                    settlement_name=prio.settlement_name,
                    priority_score=prio.priority_score,
                    category=cat_eval.category,
                    unit=unit,
                    deficit_quantity=deficit,
                    recommended_quantity=alloc,
                    unmet_quantity=unmet,
                    source_depot_code=best_depot.code,
                    source_depot_name=depot_by_code[best_depot.code].name,
                    route_passable=True,
                    route_distance_km=best_dist,
                    route_nodes=best_path,
                    action_note=(
                        "Recommended pre-positioning via passable corridor; "
                        "pending human command approval."
                        if unmet == 0.0
                        else f"Partial coverage from {best_depot.code}; {unmet} {unit} unmet."
                    ),
                )
            )

    return DepotStagingPlanResponse(
        district_code=district_code,
        target_days_coverage=target_days,
        evaluated_at=ts,
        decision_status="recommendation_only",
        requires_human_approval=True,
        advisory_notice=HUMAN_APPROVAL_NOTICE,
        provenance=DataProvenance.ESTIMATED,
        closed_passes=closed_passes,
        recommendations=recommendations,
    )
