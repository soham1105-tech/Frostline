"""Deterministic Himalayan road routing, detour planning, and evacuation corridor engine."""

from __future__ import annotations

from datetime import UTC, datetime
from itertools import islice

import networkx as nx

from frostline.core.provenance import DataProvenance
from frostline.geospatial.graph import build_road_graph
from frostline.geospatial.models import (
    MountainPass,
    OperationalStatus,
    RoadSegment,
    Settlement,
    SupplyDepot,
)
from frostline.intelligence.schemas import (
    BlockedRoadDetectionItem,
    EvacuationRouteOption,
    SettlementEvacuationPlanResponse,
)

# Transparent Himalayan mountain road travel-speed assumptions (explicitly surfaced to commanders)
MOUNTAIN_SPEED_OPEN_KMH = 32.0
MOUNTAIN_SPEED_RESTRICTED_KMH = 18.0
HIGH_ALTITUDE_THRESHOLD_M = 3800
HIGH_ALTITUDE_SPEED_FACTOR = 0.82
SNOW_ADVISORY_SPEED_FACTOR = 0.78

ROUTING_ASSUMPTIONS = [
    f"Estimated Himalayan convoy speed: {MOUNTAIN_SPEED_OPEN_KMH:.0f} km/h on open/unknown "
    f"corridors and {MOUNTAIN_SPEED_RESTRICTED_KMH:.0f} km/h on restricted segments.",
    f"High-altitude segments (>{HIGH_ALTITUDE_THRESHOLD_M} m) incur an "
    f"{HIGH_ALTITUDE_SPEED_FACTOR:.2f}x speed factor; active snowfall (>10 cm/24h) incurs "
    f"{SNOW_ADVISORY_SPEED_FACTOR:.2f}x.",
    "Evacuation targets prioritize district supply depot hubs (Keylong, Udaipur, Kaza) and "
    "all-weather tunnel portals (Atal Tunnel) reachable over passable NetworkX corridors.",
]

EVACUATION_APPROVAL_NOTICE = (
    "Deterministic evacuation route analysis only; NOT an evacuation order or movement clearance. "
    "BRO/HP Police road verification and human incident commander authorization are mandatory."
)


def estimate_segment_travel_minutes(
    *,
    length_km: float,
    operational_status: str,
    max_elevation_m: int,
    heavy_snow_advisory: bool = False,
) -> float:
    speed = (
        MOUNTAIN_SPEED_RESTRICTED_KMH
        if operational_status == OperationalStatus.RESTRICTED.value
        else MOUNTAIN_SPEED_OPEN_KMH
    )
    if max_elevation_m > HIGH_ALTITUDE_THRESHOLD_M:
        speed *= HIGH_ALTITUDE_SPEED_FACTOR
    if heavy_snow_advisory:
        speed *= SNOW_ADVISORY_SPEED_FACTOR
    return round((max(length_km, 0.1) / max(speed, 5.0)) * 60.0, 1)


def compute_settlement_evacuation_plan(
    *,
    district_code: str,
    origin: Settlement,
    settlements: list[Settlement],
    passes: list[MountainPass],
    road_segments: list[RoadSegment],
    depots: list[SupplyDepot],
    blocked_roads: list[BlockedRoadDetectionItem],
    target_settlement_code: str | None = None,
    avoid_suspected_blockages: bool = False,
    heavy_snow_advisory: bool = False,
    max_alternatives: int = 3,
    now: datetime | None = None,
) -> SettlementEvacuationPlanResponse:
    """Compute primary and alternative evacuation corridors with blocked-road awareness."""
    ts = now or datetime.now(UTC)
    limitations: list[str] = []

    suspected_blocked_codes = {
        b.segment_code for b in blocked_roads if b.detection_state == "suspected_blocked_unverified"
    }
    confirmed_blocked_codes = {
        b.segment_code for b in blocked_roads if b.detection_state == "confirmed_blocked"
    }

    exclude_segments = set(suspected_blocked_codes) if avoid_suspected_blockages else set()
    graph, closed_passes, closed_segments = build_road_graph(
        settlements=settlements,
        passes=passes,
        road_segments=road_segments,
        exclude_segments=exclude_segments,
    )

    pass_by_code = {p.code: p for p in passes}
    settlement_by_code = {s.code: s for s in settlements}

    # Build candidate safe destinations:
    # 1. Explicit target settlement if requested
    # 2. District supply depot hubs (prefer lower elevation / HQ) + tunnel exits
    destinations: list[tuple[str, str, str]] = []
    if target_settlement_code and target_settlement_code in settlement_by_code:
        t_s = settlement_by_code[target_settlement_code]
        destinations.append((t_s.code, t_s.name, "target_settlement"))
    else:
        seen_dest: set[str] = set()
        for depot in sorted(depots, key=lambda d: (d.elevation_m, d.code)):
            if depot.settlement_code != origin.code and depot.settlement_code not in seen_dest:
                destinations.append((depot.settlement_code, depot.name, "supply_depot_hub"))
                seen_dest.add(depot.settlement_code)
        for mp in passes:
            if mp.is_tunnel and mp.code in graph and mp.code not in seen_dest:
                destinations.append((mp.code, mp.name, "tunnel_exit"))
                seen_dest.add(mp.code)

    candidate_routes: list[EvacuationRouteOption] = []

    if origin.code in graph:
        for dest_code, dest_name, dest_type in destinations:
            if dest_code not in graph or dest_code == origin.code:
                continue
            try:
                simple_paths = list(
                    islice(
                        nx.shortest_simple_paths(graph, origin.code, dest_code, weight="weight"),
                        2,
                    )
                )
            except (nx.NetworkXNoPath, nx.NodeNotFound):
                continue

            for path in simple_paths:
                seg_codes: list[str] = []
                passes_hit: list[str] = []
                restricted_segs: list[str] = []
                suspected_segs: list[str] = []
                total_km = 0.0
                total_min = 0.0
                max_elev = origin.elevation_m

                for u, v in zip(path[:-1], path[1:], strict=False):
                    edge = graph[u][v]
                    seg_code = str(edge["segment_code"])
                    seg_codes.append(seg_code)
                    length_km = float(edge["length_km"])
                    op_status = str(edge["operational_status"])
                    edge_elev = int(edge.get("max_elevation_m", origin.elevation_m))
                    total_km += length_km
                    max_elev = max(max_elev, edge_elev)
                    total_min += estimate_segment_travel_minutes(
                        length_km=length_km,
                        operational_status=op_status,
                        max_elevation_m=edge_elev,
                        heavy_snow_advisory=heavy_snow_advisory,
                    )
                    if op_status == OperationalStatus.RESTRICTED.value:
                        restricted_segs.append(seg_code)
                    if seg_code in suspected_blocked_codes:
                        suspected_segs.append(seg_code)
                    p_code = edge.get("pass_code")
                    if p_code and p_code not in passes_hit:
                        passes_hit.append(str(p_code))
                    if v in pass_by_code and v not in passes_hit:
                        passes_hit.append(v)

                # Route risk (0..100): elevation + restricted + suspected + high passes
                non_tunnel_passes = [
                    pc for pc in passes_hit if pc in pass_by_code and not pass_by_code[pc].is_tunnel
                ]
                route_risk = min(
                    100.0,
                    round(
                        max(0.0, (max_elev - 2800.0) / 2200.0) * 35.0
                        + len(non_tunnel_passes) * 15.0
                        + len(restricted_segs) * 18.0
                        + len(suspected_segs) * 28.0
                        + (10.0 if heavy_snow_advisory else 0.0),
                        2,
                    ),
                )
                route_status = (
                    "suspected_hazard"
                    if suspected_segs
                    else "restricted_caution"
                    if restricted_segs
                    else "passable"
                )
                pass_names_hit = [
                    pass_by_code[pc].name if pc in pass_by_code else pc for pc in passes_hit
                ]
                explanation = (
                    f"{round(total_km, 1)} km (~{round(total_min)} min) to {dest_name}"
                    + (
                        f" via {', '.join(pass_names_hit)}"
                        if pass_names_hit
                        else " along valley road"
                    )
                    + (
                        f" · {len(suspected_segs)} reported roadblock(s) waiting for check"
                        if suspected_segs
                        else ""
                    )
                )
                candidate_routes.append(
                    EvacuationRouteOption(
                        rank=0,
                        destination_code=dest_code,
                        destination_name=dest_name,
                        destination_type=dest_type,  # type: ignore[arg-type]
                        is_primary=False,
                        node_codes=path,
                        segment_codes=seg_codes,
                        passes_traversed=passes_hit,
                        restricted_segments=restricted_segs,
                        suspected_blocked_segments=suspected_segs,
                        total_distance_km=round(total_km, 2),
                        detour_delta_km=0.0,
                        max_elevation_m=max_elev,
                        estimated_travel_minutes=round(total_min, 1),
                        route_risk_score=route_risk,
                        route_status=route_status,  # type: ignore[arg-type]
                        explanation=explanation,
                    )
                )

    # Deduplicate identical segment paths and rank by passability, route risk, then distance
    deduped: list[EvacuationRouteOption] = []
    seen_paths: set[tuple[str, ...]] = set()
    candidate_routes.sort(
        key=lambda r: (
            0
            if r.route_status == "passable"
            else (1 if r.route_status == "restricted_caution" else 2),
            r.total_distance_km + r.route_risk_score * 0.4,
            r.destination_code,
        )
    )
    for item in candidate_routes:
        key = tuple(item.segment_codes)
        if key not in seen_paths:
            seen_paths.add(key)
            deduped.append(item)

    selected = deduped[: max_alternatives + 1]
    base_dist = selected[0].total_distance_km if selected else 0.0
    for idx, route in enumerate(selected, start=1):
        route.rank = idx
        route.is_primary = idx == 1
        route.detour_delta_km = round(max(0.0, route.total_distance_km - base_dist), 2)

    primary = selected[0] if selected else None
    alternatives = selected[1:] if len(selected) > 1 else []

    # Check if origin is itself a supply depot hub with local shelter capacity
    origin_is_depot = any(d.settlement_code == origin.code for d in depots)
    adj_blocked = [
        seg.code
        for seg in road_segments
        if (seg.from_node_code == origin.code or seg.to_node_code == origin.code)
        and (seg.code in confirmed_blocked_codes or seg.code in closed_segments)
    ]

    if primary is None:
        feasibility = "airlift_or_clearance_required"
        if origin_is_depot:
            limitations.append(
                f"{origin.name} hosts a local supply depot, "
                "but outward evacuation corridors are blocked."
            )
        else:
            limitations.append(
                f"No passable ground evacuation route from {origin.name}; BRO snow clearance or "
                "rotary-wing airlift assessment required."
            )
    elif primary.route_status in {"restricted_caution", "suspected_hazard"}:
        feasibility = "restricted_caution"
    elif adj_blocked:
        feasibility = "detour_only"
    else:
        feasibility = "direct_passable"

    unknown_count = sum(
        1 for seg in road_segments if seg.operational_status == OperationalStatus.UNKNOWN.value
    )
    if unknown_count > 0:
        limitations.append(
            f"{unknown_count} of {len(road_segments)} district roads have not been checked on the "
            "ground yet."
        )
    if suspected_blocked_codes and not avoid_suspected_blockages:
        limitations.append(
            f"{len(suspected_blocked_codes)} road(s) have unconfirmed blockage reports — turn on "
            "'Skip Reported Roadblocks' to check alternate routes."
        )

    return SettlementEvacuationPlanResponse(
        district_code=district_code,
        origin_settlement_code=origin.code,
        origin_settlement_name=origin.name,
        origin_valley=origin.valley,
        origin_elevation_m=origin.elevation_m,
        evaluated_at=ts,
        avoid_suspected_blockages=avoid_suspected_blockages,
        evacuation_feasibility=feasibility,  # type: ignore[arg-type]
        primary_route=primary,
        alternative_routes=alternatives,
        blocked_corridors_affecting_origin=sorted(set(adj_blocked + closed_passes)),
        provenance=DataProvenance.ESTIMATED,
        assumptions=ROUTING_ASSUMPTIONS,
        data_limitations=limitations,
        requires_human_approval=True,
        advisory_notice=EVACUATION_APPROVAL_NOTICE,
    )
