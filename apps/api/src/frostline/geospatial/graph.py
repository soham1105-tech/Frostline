"""Deterministic NetworkX road-network representation and connectivity analysis.

Road-graph routing concepts adapted from MIT-licensed
Hirakhyzer/disaster-response-intelligence-platform (routes.py).
"""

from __future__ import annotations

from collections.abc import Iterable

import networkx as nx

from frostline.core.provenance import DataProvenance
from frostline.geospatial.models import (
    MountainPass,
    OperationalStatus,
    RoadSegment,
    Settlement,
    SupplyDepot,
)
from frostline.geospatial.schemas import RoadConnectivityResponse, SettlementAccessMetrics


def build_road_graph(
    *,
    settlements: Iterable[Settlement],
    passes: Iterable[MountainPass],
    road_segments: Iterable[RoadSegment],
    exclude_passes: set[str] | None = None,
    exclude_segments: set[str] | None = None,
) -> tuple[nx.Graph, list[str], list[str]]:
    """Construct an undirected passability-filtered NetworkX road graph."""
    excluded = set(exclude_passes or set())
    excluded_segs = set(exclude_segments or set())
    closed_passes: list[str] = []
    closed_segments: list[str] = []

    graph = nx.Graph()

    for s in settlements:
        graph.add_node(
            s.code,
            node_type="settlement",
            name=s.name,
            valley=s.valley,
            elevation_m=s.elevation_m,
        )

    for p in passes:
        is_closed = p.operational_status == OperationalStatus.CLOSED.value or p.code in excluded
        if is_closed:
            closed_passes.append(p.code)
            continue
        graph.add_node(
            p.code,
            node_type="mountain_pass",
            name=p.name,
            elevation_m=p.elevation_m,
            is_tunnel=p.is_tunnel,
        )

    closed_pass_set = set(closed_passes)

    for seg in road_segments:
        seg_closed = (
            seg.operational_status == OperationalStatus.CLOSED.value
            or seg.code in excluded_segs
            or (seg.pass_code is not None and seg.pass_code in closed_pass_set)
            or seg.from_node_code in closed_pass_set
            or seg.to_node_code in closed_pass_set
        )
        if seg_closed:
            closed_segments.append(seg.code)
            continue
        if seg.from_node_code not in graph or seg.to_node_code not in graph:
            closed_segments.append(seg.code)
            continue

        # Restricted segments remain passable but incur a transparent traversal weight penalty.
        penalty = 1.5 if seg.operational_status == OperationalStatus.RESTRICTED.value else 1.0
        graph.add_edge(
            seg.from_node_code,
            seg.to_node_code,
            segment_code=seg.code,
            segment_name=getattr(seg, "name", seg.code),
            highway_ref=getattr(seg, "highway_ref", ""),
            pass_code=seg.pass_code,
            max_elevation_m=int(getattr(seg, "max_elevation_m", 3000)),
            length_km=float(seg.length_km),
            weight=float(seg.length_km) * penalty,
            operational_status=seg.operational_status,
        )

    return graph, sorted(closed_passes), sorted(closed_segments)


def analyze_district_connectivity(
    *,
    district_code: str,
    settlements: list[Settlement],
    passes: list[MountainPass],
    road_segments: list[RoadSegment],
    depots: list[SupplyDepot],
    exclude_passes: set[str] | None = None,
) -> RoadConnectivityResponse:
    """Compute structural bottlenecks (cut-vertices, bridges) and depot reachability."""
    graph, closed_passes, closed_segments = build_road_graph(
        settlements=settlements,
        passes=passes,
        road_segments=road_segments,
        exclude_passes=exclude_passes,
    )

    components = nx.number_connected_components(graph) if graph.number_of_nodes() > 0 else 0
    articulation_points = (
        sorted(nx.articulation_points(graph)) if graph.number_of_nodes() > 2 else []
    )
    bridge_segments = sorted(
        graph[u][v]["segment_code"] for u, v in nx.bridges(graph)
    ) if graph.number_of_edges() > 0 else []

    depot_nodes = [(d.code, d.settlement_code) for d in depots if d.settlement_code in graph]

    settlement_access: list[SettlementAccessMetrics] = []
    isolated_settlements: list[str] = []

    for s in settlements:
        best_depot: str | None = None
        best_distance: float | None = None
        best_path: list[str] = []

        if s.code in graph:
            for depot_code, depot_settlement in depot_nodes:
                if depot_settlement == s.code:
                    best_depot = depot_code
                    best_distance = 0.0
                    best_path = [s.code]
                    break
                try:
                    path = nx.shortest_path(graph, s.code, depot_settlement, weight="weight")
                    dist = sum(
                        graph[u][v]["length_km"]
                        for u, v in zip(path[:-1], path[1:], strict=False)
                    )
                    if best_distance is None or dist < best_distance:
                        best_depot = depot_code
                        best_distance = round(dist, 2)
                        best_path = path
                except nx.NetworkXNoPath:
                    continue

        reachable = best_depot is not None
        if not reachable:
            isolated_settlements.append(s.code)

        settlement_access.append(
            SettlementAccessMetrics(
                settlement_code=s.code,
                settlement_name=s.name,
                valley=s.valley,
                reachable_from_any_depot=reachable,
                nearest_depot_code=best_depot,
                distance_to_depot_km=best_distance,
                shortest_path_nodes=best_path,
                degree=int(graph.degree[s.code]) if s.code in graph else 0,
            )
        )

    return RoadConnectivityResponse(
        district_code=district_code,
        provenance=DataProvenance.ESTIMATED,
        node_count=graph.number_of_nodes(),
        edge_count=graph.number_of_edges(),
        connected_components=components,
        closed_passes=closed_passes,
        closed_segments=closed_segments,
        articulation_points=articulation_points,
        bridge_segments=bridge_segments,
        isolated_settlements=sorted(isolated_settlements),
        settlement_access=settlement_access,
    )
