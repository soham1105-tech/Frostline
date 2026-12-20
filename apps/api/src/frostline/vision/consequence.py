"""PostGIS + NetworkX Geospatial Consequence Engine for visual incident locations."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import networkx as nx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.geospatial.graph import analyze_district_connectivity, build_road_graph
from frostline.geospatial.models import MountainPass, RoadSegment, Settlement, SupplyDepot
from frostline.resources.engine import evaluate_settlement_survival
from frostline.resources.models import SettlementDemographics, SettlementInventory
from frostline.vision.schemas import AffectedSettlementSummary, GeospatialConsequenceAssessment
from frostline.weather.service import classify_freshness, get_latest_snapshot_map

CORRIDOR_MATCH_THRESHOLD_M = 5000.0


async def _find_nearest_entities(
    session: AsyncSession,
    *,
    district_code: str,
    latitude: float,
    longitude: float,
) -> tuple[tuple[str, float] | None, tuple[str, float] | None, tuple[str, float] | None]:
    """Use PostGIS geodesic ST_Distance to locate nearest road segment, pass, and settlement."""
    params = {"district": district_code, "lon": longitude, "lat": latitude}

    road_row = (
        await session.execute(
            text(
                "SELECT code, ST_Distance(geom::geography, "
                "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) AS dist_m "
                "FROM road_segments WHERE district_code = :district "
                "ORDER BY dist_m ASC LIMIT 1"
            ),
            params,
        )
    ).first()

    pass_row = (
        await session.execute(
            text(
                "SELECT code, ST_Distance(geom::geography, "
                "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) AS dist_m "
                "FROM mountain_passes WHERE district_code = :district "
                "ORDER BY dist_m ASC LIMIT 1"
            ),
            params,
        )
    ).first()

    settlement_row = (
        await session.execute(
            text(
                "SELECT code, ST_Distance(geom::geography, "
                "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) AS dist_m "
                "FROM settlements WHERE district_code = :district "
                "ORDER BY dist_m ASC LIMIT 1"
            ),
            params,
        )
    ).first()

    nearest_road = (str(road_row[0]), round(float(road_row[1]), 1)) if road_row else None
    nearest_pass = (str(pass_row[0]), round(float(pass_row[1]), 1)) if pass_row else None
    nearest_settlement = (
        (str(settlement_row[0]), round(float(settlement_row[1]), 1)) if settlement_row else None
    )
    return nearest_road, nearest_pass, nearest_settlement


async def assess_geospatial_consequences(
    session: AsyncSession,
    *,
    district_code: str,
    latitude: float,
    longitude: float,
    gps_accuracy_m: float | None = None,
) -> GeospatialConsequenceAssessment:
    """Compute road disruption, affected settlements, depots, weather, and verified exposure."""
    now = datetime.now(UTC)
    missing_inputs: list[str] = []
    limitations: list[str] = []

    if gps_accuracy_m is None:
        limitations.append("GPS horizontal accuracy not supplied; corridor matching less certain.")
    elif gps_accuracy_m > 250.0:
        limitations.append(
            f"Low GPS accuracy (±{gps_accuracy_m:.0f} m); road-segment matching may be imprecise."
        )

    settlements = list(
        (
            await session.execute(
                select(Settlement).where(Settlement.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )
    passes = list(
        (
            await session.execute(
                select(MountainPass).where(MountainPass.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )
    road_segments = list(
        (
            await session.execute(
                select(RoadSegment).where(RoadSegment.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )
    depots = list(
        (
            await session.execute(
                select(SupplyDepot).where(SupplyDepot.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )

    settlement_by_code = {s.code: s for s in settlements}
    pass_by_code = {p.code: p for p in passes}
    road_by_code = {r.code: r for r in road_segments}
    depot_by_code = {d.code: d for d in depots}

    nearest_road_res, nearest_pass_res, nearest_settlement_res = await _find_nearest_entities(
        session,
        district_code=district_code,
        latitude=latitude,
        longitude=longitude,
    )

    nearest_road = road_by_code.get(nearest_road_res[0]) if nearest_road_res else None
    dist_road_m = nearest_road_res[1] if nearest_road_res else None
    within_corridor = dist_road_m is not None and dist_road_m <= CORRIDOR_MATCH_THRESHOLD_M

    nearest_pass = pass_by_code.get(nearest_pass_res[0]) if nearest_pass_res else None
    dist_pass_m = nearest_pass_res[1] if nearest_pass_res else None

    nearest_settlement = (
        settlement_by_code.get(nearest_settlement_res[0]) if nearest_settlement_res else None
    )
    dist_settlement_m = nearest_settlement_res[1] if nearest_settlement_res else None

    if not within_corridor:
        limitations.append(
            "Incident coordinates are >5 km from mapped primary road segments; "
            "road-network disruption not assumed."
        )

    # Baseline vs. hypothetical single-segment disruption (strictly in-memory, zero DB mutation)
    baseline = analyze_district_connectivity(
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=road_segments,
        depots=depots,
    )
    baseline_access = {a.settlement_code: a for a in baseline.settlement_access}

    is_bridge = False
    alt_route_available: bool | None = None
    newly_isolated: list[str] = []
    affected_codes_impact: dict[str, tuple[str, float | None, float | None]] = {}

    if within_corridor and nearest_road is not None:
        is_bridge = nearest_road.code in set(baseline.bridge_segments)
        remaining_segments = [r for r in road_segments if r.code != nearest_road.code]
        disrupted = analyze_district_connectivity(
            district_code=district_code,
            settlements=settlements,
            passes=passes,
            road_segments=remaining_segments,
            depots=depots,
        )
        disrupted_access = {a.settlement_code: a for a in disrupted.settlement_access}

        disrupted_graph, _, _ = build_road_graph(
            settlements=settlements,
            passes=passes,
            road_segments=remaining_segments,
        )
        if (
            nearest_road.from_node_code in disrupted_graph
            and nearest_road.to_node_code in disrupted_graph
        ):
            alt_route_available = nx.has_path(
                disrupted_graph, nearest_road.from_node_code, nearest_road.to_node_code
            )
        else:
            alt_route_available = False

        for s in settlements:
            base_m = baseline_access.get(s.code)
            disp_m = disrupted_access.get(s.code)
            if base_m is None or disp_m is None:
                continue
            if base_m.reachable_from_any_depot and not disp_m.reachable_from_any_depot:
                newly_isolated.append(s.code)
                affected_codes_impact[s.code] = (
                    "isolated_from_depots",
                    base_m.distance_to_depot_km,
                    None,
                )
            elif (
                base_m.distance_to_depot_km is not None
                and disp_m.distance_to_depot_km is not None
                and disp_m.distance_to_depot_km > base_m.distance_to_depot_km + 0.5
            ):
                affected_codes_impact[s.code] = (
                    "detour_increased",
                    base_m.distance_to_depot_km,
                    disp_m.distance_to_depot_km,
                )

        # Include settlements directly anchored at endpoints of the impacted road segment
        for endpoint in (nearest_road.from_node_code, nearest_road.to_node_code):
            if endpoint in settlement_by_code and endpoint not in affected_codes_impact:
                base_m = baseline_access.get(endpoint)
                disp_m = disrupted_access.get(endpoint)
                affected_codes_impact[endpoint] = (
                    "corridor_adjacent",
                    base_m.distance_to_depot_km if base_m else None,
                    disp_m.distance_to_depot_km if disp_m else None,
                )
        # If a pass-to-pass segment had no settlement endpoints, anchor nearest settlement
        if not affected_codes_impact and nearest_settlement is not None:
            base_m = baseline_access.get(nearest_settlement.code)
            disp_m = disrupted_access.get(nearest_settlement.code)
            affected_codes_impact[nearest_settlement.code] = (
                "corridor_adjacent",
                base_m.distance_to_depot_km if base_m else None,
                disp_m.distance_to_depot_km if disp_m else None,
            )
    elif nearest_settlement is not None and (dist_settlement_m or 0.0) <= 5000.0:
        base_m = baseline_access.get(nearest_settlement.code)
        affected_codes_impact[nearest_settlement.code] = (
            "corridor_adjacent",
            base_m.distance_to_depot_km if base_m else None,
            base_m.distance_to_depot_km if base_m else None,
        )

    # Load verified demographics, inventories, and Open-Meteo weather (zero fabrication)
    demo_rows = {
        d.settlement_code: d
        for d in (
            await session.execute(
                select(SettlementDemographics).where(
                    SettlementDemographics.district_code == district_code
                )
            )
        )
        .scalars()
        .all()
    }
    inv_rows = (
        await session.execute(
            select(SettlementInventory).where(
                SettlementInventory.district_code == district_code
            )
        )
    ).scalars().all()
    inv_by_settlement: dict[str, dict[str, SettlementInventory]] = {}
    for inv in inv_rows:
        inv_by_settlement.setdefault(inv.settlement_code, {})[inv.category] = inv

    weather_map = await get_latest_snapshot_map(session, district_code)

    affected_summaries: list[AffectedSettlementSummary] = []
    verified_pop_values: list[int] = []
    verified_vuln_values: list[int] = []
    missing_demo_count = 0
    missing_stock_count = 0

    for code, (impact_type, base_km, disp_km) in affected_codes_impact.items():
        s = settlement_by_code[code]
        demo = demo_rows.get(code)
        if demo is None:
            missing_demo_count += 1
        else:
            verified_pop_values.append(demo.total_population)
            verified_vuln_values.append(demo.vulnerable_total)

        inv_map = inv_by_settlement.get(code, {})
        survival = evaluate_settlement_survival(
            settlement=s,
            demographics=demo,
            inventories_by_category=inv_map,
            weather_snapshot=weather_map.get(code),
            now=now,
        )
        if survival.min_days_of_supply is None:
            missing_stock_count += 1

        affected_summaries.append(
            AffectedSettlementSummary(
                settlement_code=s.code,
                settlement_name=s.name,
                valley=s.valley,
                impact_type=impact_type,  # type: ignore[arg-type]
                baseline_depot_km=base_km,
                disrupted_depot_km=disp_km,
                verified_population=demo.total_population if demo else None,
                verified_vulnerable_population=demo.vulnerable_total if demo else None,
                min_days_of_supply=survival.min_days_of_supply,
            )
        )

    if affected_summaries and missing_demo_count == len(affected_summaries):
        missing_inputs.append("verified_settlement_demographics")
        limitations.append(
            "Verified demographics not recorded for affected settlements; exposure unmeasured."
        )
    elif missing_demo_count > 0:
        limitations.append(
            f"Demographics missing for {missing_demo_count}/{len(affected_summaries)} settlements."
        )

    if affected_summaries and missing_stock_count == len(affected_summaries):
        missing_inputs.append("settlement_survival_inventory")

    # Nearest reachable depot relative to nearest settlement
    nearest_depot_code: str | None = None
    nearest_depot_name: str | None = None
    nearest_depot_km: float | None = None
    if nearest_settlement is not None:
        ref_access = baseline_access.get(nearest_settlement.code)
        if ref_access and ref_access.nearest_depot_code:
            nearest_depot_code = ref_access.nearest_depot_code
            depot_obj = depot_by_code.get(nearest_depot_code)
            nearest_depot_name = depot_obj.name if depot_obj else nearest_depot_code
            nearest_depot_km = ref_access.distance_to_depot_km

    # Weather context for nearest settlement
    weather_context: dict[str, Any] = {"freshness_status": "unavailable"}
    if nearest_settlement is not None:
        snap = weather_map.get(nearest_settlement.code)
        freshness, _age_min = classify_freshness(
            snap.fetched_at if snap is not None else None, now=now
        )
        if snap is None:
            missing_inputs.append("open_meteo_weather_forecast")
            limitations.append(
                f"Weather forecast not updated yet for nearest village ({nearest_settlement.name})."
            )
        else:
            weather_context = {
                "settlement_code": nearest_settlement.code,
                "settlement_name": nearest_settlement.name,
                "freshness_status": freshness.value,
                "observation_type": snap.observation_type,
                "temperature_c": snap.temperature_c,
                "next_24h_min_temp_c": snap.next_24h_min_temp_c,
                "next_24h_snowfall_cm": snap.next_24h_snowfall_cm,
                "wind_gusts_kmh": snap.wind_gusts_kmh,
                "fetched_at": snap.fetched_at.isoformat(),
            }
            if freshness.value in {"stale", "expired"}:
                limitations.append(
                    f"Weather forecast for {nearest_settlement.name} is {freshness.value}."
                )

    return GeospatialConsequenceAssessment(
        nearest_road_segment_code=nearest_road.code if nearest_road else None,
        nearest_road_segment_name=nearest_road.name if nearest_road else None,
        nearest_road_highway_ref=nearest_road.highway_ref if nearest_road else None,
        distance_to_road_m=dist_road_m,
        within_road_corridor=within_corridor,
        nearest_pass_code=nearest_pass.code if nearest_pass else None,
        nearest_pass_name=nearest_pass.name if nearest_pass else None,
        distance_to_pass_m=dist_pass_m,
        nearest_settlement_code=nearest_settlement.code if nearest_settlement else None,
        nearest_settlement_name=nearest_settlement.name if nearest_settlement else None,
        distance_to_settlement_m=dist_settlement_m,
        is_bridge_corridor=is_bridge,
        alternative_route_available=alt_route_available,
        newly_isolated_settlements=sorted(newly_isolated),
        affected_settlements=affected_summaries,
        nearest_reachable_depot_code=nearest_depot_code,
        nearest_reachable_depot_name=nearest_depot_name,
        nearest_depot_distance_km=nearest_depot_km,
        weather_context=weather_context,
        total_verified_population_exposed=sum(verified_pop_values) if verified_pop_values else None,
        total_verified_vulnerable_exposed=(
            sum(verified_vuln_values) if verified_vuln_values else None
        ),
        missing_inputs=sorted(set(missing_inputs)),
        data_limitations=limitations,
    )
