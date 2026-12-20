"""PostGIS spatial blocked-road detection and settlement geospatial risk assessment."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.core.provenance import DataProvenance
from frostline.geospatial.graph import analyze_district_connectivity
from frostline.geospatial.models import (
    MountainPass,
    OperationalStatus,
    RoadSegment,
    Settlement,
    SupplyDepot,
)
from frostline.intelligence.routing import compute_settlement_evacuation_plan
from frostline.intelligence.schemas import (
    BlockedRoadDetectionItem,
    PrioritisedEmergencyItem,
    SettlementGeospatialRiskItem,
)
from frostline.isolation.schemas import SettlementIsolationResponse
from frostline.resources.models import SettlementDemographics
from frostline.weather.models import WeatherSnapshot

CORRIDOR_BLOCKAGE_RADIUS_M = 3000.0
SETTLEMENT_INCIDENT_RADIUS_M = 10000.0
ACTIVE_INCIDENT_WINDOW_HOURS = 72


async def detect_blocked_roads_postgis(
    session: AsyncSession,
    *,
    district_code: str,
    settlements: list[Settlement],
    passes: list[MountainPass],
    road_segments: list[RoadSegment],
    depots: list[SupplyDepot],
    now: datetime | None = None,
) -> list[BlockedRoadDetectionItem]:
    """Combine official road/pass statuses with PostGIS ST_DWithin blockage report correlation."""
    ts = now or datetime.now(UTC)
    since = ts - timedelta(hours=ACTIVE_INCIDENT_WINDOW_HOURS)

    connectivity = analyze_district_connectivity(
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=road_segments,
        depots=depots,
    )
    bridge_set = set(connectivity.bridge_segments)
    pass_by_code = {p.code: p for p in passes}

    # PostGIS ST_DWithin spatial join between road segments and active blockage/hazard reports
    report_sql = text(
        """
        SELECT
            rs.code AS segment_code,
            COUNT(cr.id) AS report_count,
            COUNT(cr.id) FILTER (
                WHERE cr.verification_status IN ('community_corroborated', 'responder_verified')
            ) AS corroborated_count,
            MIN(ST_Distance(rs.geom::geography, cr.geom::geography)) AS min_dist_m
        FROM road_segments rs
        JOIN community_reports cr
          ON cr.district_code = rs.district_code
         AND cr.verification_status <> 'rejected'
         AND cr.created_at >= :since
         AND cr.category IN ('blocked_road', 'snowfall_hazard', 'infrastructure_damage')
         AND ST_DWithin(rs.geom::geography, cr.geom::geography, :radius_m)
        WHERE rs.district_code = :district_code
        GROUP BY rs.code
        """
    )
    report_rows = (
        (
            await session.execute(
                report_sql,
                {
                    "district_code": district_code,
                    "since": since,
                    "radius_m": CORRIDOR_BLOCKAGE_RADIUS_M,
                },
            )
        )
        .mappings()
        .all()
    )
    rep_by_seg: dict[str, dict[str, Any]] = {str(r["segment_code"]): dict(r) for r in report_rows}

    visual_sql = text(
        """
        SELECT
            rs.code AS segment_code,
            COUNT(vc.id) AS cluster_count,
            MIN(ST_Distance(rs.geom::geography, vc.centroid_geom::geography)) AS min_dist_m
        FROM road_segments rs
        JOIN visual_incident_clusters vc
          ON vc.district_code = rs.district_code
         AND vc.verification_status <> 'rejected'
         AND vc.created_at >= :since
         AND vc.primary_category IN (
             'snow_blocked_road',
             'landslide_rockfall',
             'avalanche_debris',
             'damaged_bridge_infrastructure'
         )
         AND ST_DWithin(rs.geom::geography, vc.centroid_geom::geography, :radius_m)
        WHERE rs.district_code = :district_code
        GROUP BY rs.code
        """
    )
    visual_rows = (
        (
            await session.execute(
                visual_sql,
                {
                    "district_code": district_code,
                    "since": since,
                    "radius_m": CORRIDOR_BLOCKAGE_RADIUS_M,
                },
            )
        )
        .mappings()
        .all()
    )
    vis_by_seg: dict[str, dict[str, Any]] = {str(r["segment_code"]): dict(r) for r in visual_rows}

    results: list[BlockedRoadDetectionItem] = []
    for seg in sorted(road_segments, key=lambda r: r.code):
        linked_pass = pass_by_code.get(seg.pass_code) if seg.pass_code else None
        pass_closed = linked_pass is not None and (
            linked_pass.operational_status == OperationalStatus.CLOSED.value
        )
        pass_restricted = linked_pass is not None and (
            linked_pass.operational_status == OperationalStatus.RESTRICTED.value
        )

        rep = rep_by_seg.get(seg.code)
        vis = vis_by_seg.get(seg.code)
        rep_count = int(rep["report_count"]) if rep else 0
        corr_count = int(rep["corroborated_count"]) if rep else 0
        vis_count = int(vis["cluster_count"]) if vis else 0

        dists = [
            float(d)
            for d in (
                rep["min_dist_m"] if rep else None,
                vis["min_dist_m"] if vis else None,
            )
            if d is not None
        ]
        min_dist_m = round(min(dists), 1) if dists else None

        if seg.operational_status == OperationalStatus.CLOSED.value or pass_closed:
            state = "confirmed_blocked"
            prov = (
                DataProvenance(seg.status_provenance)
                if seg.status_provenance
                else DataProvenance.VERIFIED
            )
            req_verify = False
            summary = (
                f"Officially closed ({linked_pass.name} closed)."
                if pass_closed and linked_pass
                else f"Segment status verified closed ({seg.status_source or 'official update'})."
            )
        elif seg.operational_status == OperationalStatus.RESTRICTED.value or pass_restricted:
            state = "confirmed_restricted"
            prov = (
                DataProvenance(seg.status_provenance)
                if seg.status_provenance
                else DataProvenance.VERIFIED
            )
            req_verify = (rep_count + vis_count) > 0
            summary = "Officially restricted corridor" + (
                f" with {rep_count + vis_count} recent hazard report(s) within 3 km."
                if (rep_count + vis_count) > 0
                else "."
            )
        elif (rep_count + vis_count) > 0:
            state = "suspected_blocked_unverified"
            prov = DataProvenance.ESTIMATED
            req_verify = True
            total_near = rep_count + vis_count
            summary = (
                f"{total_near} local report(s) near this road — waiting for a field officer to "
                "check on the ground."
            )
        else:
            state = "passable_or_unknown"
            prov = (
                DataProvenance(seg.status_provenance)
                if seg.status_provenance
                else DataProvenance.ESTIMATED
            )
            req_verify = seg.operational_status == OperationalStatus.UNKNOWN.value
            summary = (
                "No blockage reports on this road."
                if seg.operational_status != OperationalStatus.UNKNOWN.value
                else "No blockage reports yet; road needs a ground check."
            )

        results.append(
            BlockedRoadDetectionItem(
                segment_code=seg.code,
                segment_name=seg.name,
                highway_ref=seg.highway_ref,
                from_node_code=seg.from_node_code,
                to_node_code=seg.to_node_code,
                pass_code=seg.pass_code,
                official_status=seg.operational_status,
                detection_state=state,  # type: ignore[arg-type]
                is_bridge_corridor=seg.code in bridge_set,
                matched_report_count=rep_count,
                matched_visual_cluster_count=vis_count,
                corroborated_report_count=corr_count,
                nearest_report_distance_m=min_dist_m,
                evidence_summary=summary,
                provenance=prov,
                requires_field_verification=req_verify,
            )
        )

    # Order most actionable blockages first
    order_map = {
        "confirmed_blocked": 0,
        "suspected_blocked_unverified": 1,
        "confirmed_restricted": 2,
        "passable_or_unknown": 3,
    }
    results.sort(
        key=lambda b: (order_map[b.detection_state], not b.is_bridge_corridor, b.segment_code)
    )
    return results


async def compute_settlement_geospatial_risk_zones(
    session: AsyncSession,
    *,
    district_code: str,
    settlements: list[Settlement],
    passes: list[MountainPass],
    road_segments: list[RoadSegment],
    depots: list[SupplyDepot],
    isolation_by_code: dict[str, SettlementIsolationResponse],
    demographics_by_code: dict[str, SettlementDemographics],
    weather_by_code: dict[str, WeatherSnapshot],
    blocked_roads: list[BlockedRoadDetectionItem],
    prioritised_incidents: list[PrioritisedEmergencyItem],
    avoid_suspected_blockages: bool = False,
    now: datetime | None = None,
) -> list[SettlementGeospatialRiskItem]:
    """Compute PostGIS 10 km incident density, evacuation feasibility, and exposure risk zones."""
    ts = now or datetime.now(UTC)
    since = ts - timedelta(hours=ACTIVE_INCIDENT_WINDOW_HOURS)

    # PostGIS ST_DWithin count of active reports & visual clusters within 10 km of each settlement
    density_sql = text(
        """
        SELECT
            s.code AS settlement_code,
            (
                SELECT COUNT(*) FROM community_reports cr
                WHERE cr.district_code = s.district_code
                  AND cr.verification_status <> 'rejected'
                  AND cr.created_at >= :since
                  AND ST_DWithin(s.geom::geography, cr.geom::geography, :radius_m)
            ) + (
                SELECT COUNT(*) FROM visual_incident_clusters vc
                WHERE vc.district_code = s.district_code
                  AND vc.verification_status <> 'rejected'
                  AND vc.created_at >= :since
                  AND ST_DWithin(s.geom::geography, vc.centroid_geom::geography, :radius_m)
            ) AS incident_count
        FROM settlements s
        WHERE s.district_code = :district_code
        """
    )
    density_rows = (
        (
            await session.execute(
                density_sql,
                {
                    "district_code": district_code,
                    "since": since,
                    "radius_m": SETTLEMENT_INCIDENT_RADIUS_M,
                },
            )
        )
        .mappings()
        .all()
    )
    density_by_code = {str(r["settlement_code"]): int(r["incident_count"]) for r in density_rows}

    high_prio_by_settlement: dict[str, int] = {}
    for inc in prioritised_incidents:
        if inc.nearest_settlement_code and inc.priority_tier in {"P0", "P1"}:
            high_prio_by_settlement[inc.nearest_settlement_code] = (
                high_prio_by_settlement.get(inc.nearest_settlement_code, 0) + 1
            )

    blocked_by_seg = {b.segment_code: b for b in blocked_roads}
    zones: list[SettlementGeospatialRiskItem] = []

    for s in settlements:
        iso = isolation_by_code[s.code]
        demo = demographics_by_code.get(s.code)
        wx = weather_by_code.get(s.code)
        heavy_snow = bool(wx and (wx.next_24h_snowfall_cm or 0.0) >= 10.0)

        evac = compute_settlement_evacuation_plan(
            district_code=district_code,
            origin=s,
            settlements=settlements,
            passes=passes,
            road_segments=road_segments,
            depots=depots,
            blocked_roads=blocked_roads,
            avoid_suspected_blockages=avoid_suspected_blockages,
            heavy_snow_advisory=heavy_snow,
            now=ts,
        )

        adj_segs = [
            seg.code
            for seg in road_segments
            if seg.from_node_code == s.code or seg.to_node_code == s.code
        ]
        confirmed_blk = sum(
            1
            for code in adj_segs
            if code in blocked_by_seg
            and blocked_by_seg[code].detection_state == "confirmed_blocked"
        )
        suspected_blk = sum(
            1
            for code in adj_segs
            if code in blocked_by_seg
            and blocked_by_seg[code].detection_state == "suspected_blocked_unverified"
        )

        inc_10km = density_by_code.get(s.code, 0)
        hp_10km = high_prio_by_settlement.get(s.code, 0)

        # Population exposure with strict verified vs. Census 2011 fallback transparency
        limitations = list(iso.data_limitations)
        if demo is not None:
            exposed_pop: int | None = demo.total_population
            vuln_pop: int | None = demo.vulnerable_total
            vuln_share: float | None = round(
                (demo.vulnerable_total / max(demo.total_population, 1)) * 100.0, 1
            )
            exp_basis = "verified_demographics"
            exp_prov = DataProvenance(demo.provenance)
        elif s.population_census_2011 is not None:
            exposed_pop = int(s.population_census_2011)
            vuln_pop = None
            vuln_share = None
            exp_basis = "census_2011_fallback"
            exp_prov = DataProvenance.ESTIMATED
            limitations.append(
                "Using Census of India 2011 population fallback "
                "(verified vulnerable breakdown unrecorded)."
            )
        else:
            exposed_pop = None
            vuln_pop = None
            vuln_share = None
            exp_basis = "unavailable"
            exp_prov = DataProvenance.ESTIMATED
            limitations.append("Population exposure unavailable.")

        # Composite geospatial risk (0..100):
        # 55% isolation + 20% PostGIS incident pressure + 15% evacuation + 10% corridor blockages
        inc_pressure = min(100.0, inc_10km * 18.0 + hp_10km * 25.0)
        evac_fragility = (
            100.0
            if evac.evacuation_feasibility == "airlift_or_clearance_required"
            else 70.0
            if evac.evacuation_feasibility == "detour_only"
            else 50.0
            if evac.evacuation_feasibility == "restricted_caution"
            else 15.0
            if len(evac.alternative_routes) == 0
            else 5.0
        )
        blockage_pts = min(100.0, confirmed_blk * 55.0 + suspected_blk * 35.0)
        composite = round(
            min(
                100.0,
                0.55 * iso.risk_score
                + 0.20 * inc_pressure
                + 0.15 * evac_fragility
                + 0.10 * blockage_pts,
            ),
            2,
        )

        band = (
            "critical"
            if composite >= 75.0
            else "high"
            if composite >= 55.0
            else "moderate"
            if composite >= 30.0
            else "low"
        )

        drivers: list[str] = []
        if evac.evacuation_feasibility == "airlift_or_clearance_required":
            drivers.append("Evacuation cut off (no passable ground corridor)")
        if confirmed_blk > 0:
            drivers.append(f"{confirmed_blk} confirmed blocked adjacent corridor(s)")
        if suspected_blk > 0:
            drivers.append(f"{suspected_blk} unverified citizen blockage report(s) nearby")
        if hp_10km > 0:
            drivers.append(f"{hp_10km} P0/P1 emergency incident(s) within 10 km")
        if vuln_share is not None and vuln_share >= 20.0:
            drivers.append(f"High verified vulnerability ({vuln_share:.1f}% vulnerable residents)")
        if not drivers:
            drivers.append(f"Baseline Himalayan elevation ({s.elevation_m} m) & corridor exposure")

        risk_radius_m = int(1800 + (composite / 100.0) * 3200)

        zones.append(
            SettlementGeospatialRiskItem(
                settlement_code=s.code,
                settlement_name=s.name,
                valley=s.valley,
                latitude=s.latitude,
                longitude=s.longitude,
                elevation_m=s.elevation_m,
                composite_geospatial_risk_score=composite,
                risk_band=band,  # type: ignore[arg-type]
                isolation_risk_score=iso.risk_score,
                active_incidents_within_10km=inc_10km,
                high_priority_incidents_within_10km=hp_10km,
                suspected_corridor_blockages=suspected_blk,
                confirmed_corridor_blockages=confirmed_blk,
                evacuation_feasibility=evac.evacuation_feasibility,
                primary_evacuation_hub=(
                    evac.primary_route.destination_name if evac.primary_route else None
                ),
                primary_evacuation_km=(
                    evac.primary_route.total_distance_km if evac.primary_route else None
                ),
                alternative_route_count=len(evac.alternative_routes),
                exposed_population=exposed_pop,
                vulnerable_population=vuln_pop,
                vulnerable_share_pct=vuln_share,
                exposure_basis=exp_basis,  # type: ignore[arg-type]
                exposure_provenance=exp_prov,
                risk_radius_m=risk_radius_m,
                key_risk_drivers=drivers,
                data_limitations=sorted(set(limitations)),
            )
        )

    zones.sort(key=lambda z: (-z.composite_geospatial_risk_score, z.settlement_code))
    return zones
