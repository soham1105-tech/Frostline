"""Geospatial catalog, PostGIS spatial search, GeoJSON, and NetworkX connectivity routes."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, require_roles
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import District, Region, User, UserRole
from frostline.db.session import get_db_session
from frostline.events.broker import operational_broker
from frostline.events.models import EventSeverity
from frostline.events.publisher import enqueue_domain_event
from frostline.geospatial.dem import DemGridResponse, get_district_dem_grid
from frostline.geospatial.graph import analyze_district_connectivity
from frostline.geospatial.models import (
    MountainPass,
    OperationalStatus,
    RoadSegment,
    Settlement,
    SupplyDepot,
)
from frostline.geospatial.offline_pack import build_district_offline_pack
from frostline.geospatial.schemas import (
    DistrictSummaryResponse,
    ListResponse,
    MountainPassResponse,
    NearbySettlementResponse,
    OperationalStatusUpdateRequest,
    RoadConnectivityResponse,
    RoadSegmentResponse,
    SettlementResponse,
    SupplyDepotResponse,
)

router = APIRouter(prefix="/geo", tags=["geospatial"])


def _to_settlement(s: Settlement) -> SettlementResponse:
    return SettlementResponse(
        code=s.code,
        district_code=s.district_code,
        name=s.name,
        valley=s.valley,
        settlement_type=s.settlement_type,
        latitude=s.latitude,
        longitude=s.longitude,
        elevation_m=s.elevation_m,
        population_census_2011=s.population_census_2011,
        provenance=DataProvenance(s.provenance),
        source=s.source,
    )


def _to_pass(p: MountainPass) -> MountainPassResponse:
    return MountainPassResponse(
        code=p.code,
        district_code=p.district_code,
        name=p.name,
        highway_ref=p.highway_ref,
        is_tunnel=p.is_tunnel,
        latitude=p.latitude,
        longitude=p.longitude,
        elevation_m=p.elevation_m,
        operational_status=OperationalStatus(p.operational_status),
        status_provenance=DataProvenance(p.status_provenance) if p.status_provenance else None,
        status_source=p.status_source,
        status_updated_at=p.status_updated_at,
        provenance=DataProvenance(p.provenance),
        source=p.source,
    )


def _to_road(r: RoadSegment) -> RoadSegmentResponse:
    return RoadSegmentResponse(
        code=r.code,
        district_code=r.district_code,
        name=r.name,
        highway_ref=r.highway_ref,
        from_node_type=r.from_node_type,
        from_node_code=r.from_node_code,
        to_node_type=r.to_node_type,
        to_node_code=r.to_node_code,
        pass_code=r.pass_code,
        length_km=round(float(r.length_km), 2),
        max_elevation_m=r.max_elevation_m,
        operational_status=OperationalStatus(r.operational_status),
        status_provenance=DataProvenance(r.status_provenance) if r.status_provenance else None,
        status_source=r.status_source,
        status_updated_at=r.status_updated_at,
        provenance=DataProvenance(r.provenance),
        source=r.source,
    )


def _to_depot(d: SupplyDepot) -> SupplyDepotResponse:
    return SupplyDepotResponse(
        code=d.code,
        district_code=d.district_code,
        settlement_code=d.settlement_code,
        name=d.name,
        depot_tier=d.depot_tier,
        latitude=d.latitude,
        longitude=d.longitude,
        elevation_m=d.elevation_m,
        provenance=DataProvenance(d.provenance),
        source=d.source,
    )


async def _ensure_district_exists(session: AsyncSession, district_code: str) -> District:
    district = await session.get(District, district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return district


@router.get("/districts", response_model=ListResponse)
async def list_districts(session: AsyncSession = Depends(get_db_session)) -> ListResponse:
    stmt = (
        select(District, Region)
        .join(Region, District.region_code == Region.code)
        .order_by(District.code.asc())
    )
    rows = (await session.execute(stmt)).all()
    items = [
        DistrictSummaryResponse(
            code=d.code,
            region_code=r.code,
            region_name=r.name,
            name=d.name,
            headquarters=d.headquarters,
            min_elevation_m=d.min_elevation_m,
            max_elevation_m=d.max_elevation_m,
            is_active=d.is_active,
            provenance=DataProvenance(d.provenance),
            source=d.source,
        )
        for d, r in rows
    ]
    return ListResponse(items=items, total=len(items))


@router.get("/districts/{district_code}/settlements", response_model=ListResponse)
async def list_settlements(
    district_code: str,
    valley: str | None = Query(default=None, max_length=80),
    session: AsyncSession = Depends(get_db_session),
) -> ListResponse:
    await _ensure_district_exists(session, district_code)
    stmt = select(Settlement).where(Settlement.district_code == district_code)
    if valley:
        stmt = stmt.where(Settlement.valley.ilike(valley.strip()))
    rows = (await session.execute(stmt.order_by(Settlement.code.asc()))).scalars().all()
    items = [_to_settlement(s) for s in rows]
    return ListResponse(items=items, total=len(items))


@router.get("/districts/{district_code}/passes", response_model=ListResponse)
async def list_passes(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> ListResponse:
    await _ensure_district_exists(session, district_code)
    rows = (
        await session.execute(
            select(MountainPass)
            .where(MountainPass.district_code == district_code)
            .order_by(MountainPass.elevation_m.desc())
        )
    ).scalars().all()
    items = [_to_pass(p) for p in rows]
    return ListResponse(items=items, total=len(items))


@router.patch("/passes/{pass_code}/status", response_model=MountainPassResponse)
async def update_pass_status(
    pass_code: str,
    body: OperationalStatusUpdateRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> MountainPassResponse:
    mp = await session.get(MountainPass, pass_code)
    if mp is None:
        raise AppError(
            code="pass_not_found",
            message=f"Mountain pass '{pass_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, mp.district_code)

    previous_status = mp.operational_status
    mp.operational_status = body.operational_status.value
    mp.status_provenance = body.status_provenance.value
    mp.status_source = body.status_source
    mp.status_updated_at = datetime.now(UTC)

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="geo.pass_status_updated",
        resource_type="mountain_pass",
        resource_id=mp.code,
        district_code=mp.district_code,
        provenance=body.status_provenance,
        payload={
            "previous_status": previous_status,
            "new_status": mp.operational_status,
            "source": body.status_source,
        },
    )
    pass_evt = await enqueue_domain_event(
        session,
        event_type="pass.status_changed",
        district_code=mp.district_code,
        aggregate_type="mountain_pass",
        aggregate_id=mp.code,
        severity=(
            EventSeverity.CRITICAL
            if mp.operational_status == OperationalStatus.CLOSED.value
            else EventSeverity.WARNING
            if mp.operational_status == OperationalStatus.RESTRICTED.value
            else EventSeverity.INFO
        ),
        provenance=body.status_provenance,
        actor_user_id=actor.id,
        payload={
            "pass_code": mp.code,
            "pass_name": mp.name,
            "previous_status": previous_status,
            "new_status": mp.operational_status,
            "source": body.status_source,
        },
    )
    await session.commit()
    operational_broker.notify(mp.district_code, pass_evt.sequence_no)
    await session.refresh(mp)
    return _to_pass(mp)


@router.get("/districts/{district_code}/roads", response_model=ListResponse)
async def list_roads(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> ListResponse:
    await _ensure_district_exists(session, district_code)
    rows = (
        await session.execute(
            select(RoadSegment)
            .where(RoadSegment.district_code == district_code)
            .order_by(RoadSegment.code.asc())
        )
    ).scalars().all()
    items = [_to_road(r) for r in rows]
    return ListResponse(items=items, total=len(items))


@router.patch("/roads/{segment_code}/status", response_model=RoadSegmentResponse)
async def update_road_status(
    segment_code: str,
    body: OperationalStatusUpdateRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> RoadSegmentResponse:
    seg = await session.get(RoadSegment, segment_code)
    if seg is None:
        raise AppError(
            code="road_segment_not_found",
            message=f"Road segment '{segment_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, seg.district_code)

    previous_status = seg.operational_status
    seg.operational_status = body.operational_status.value
    seg.status_provenance = body.status_provenance.value
    seg.status_source = body.status_source
    seg.status_updated_at = datetime.now(UTC)

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="geo.road_status_updated",
        resource_type="road_segment",
        resource_id=seg.code,
        district_code=seg.district_code,
        provenance=body.status_provenance,
        payload={
            "previous_status": previous_status,
            "new_status": seg.operational_status,
            "source": body.status_source,
        },
    )
    road_evt = await enqueue_domain_event(
        session,
        event_type="road.status_changed",
        district_code=seg.district_code,
        aggregate_type="road_segment",
        aggregate_id=seg.code,
        severity=(
            EventSeverity.HIGH
            if seg.operational_status == OperationalStatus.CLOSED.value
            else EventSeverity.WARNING
            if seg.operational_status == OperationalStatus.RESTRICTED.value
            else EventSeverity.INFO
        ),
        provenance=body.status_provenance,
        actor_user_id=actor.id,
        payload={
            "segment_code": seg.code,
            "segment_name": seg.name,
            "previous_status": previous_status,
            "new_status": seg.operational_status,
            "source": body.status_source,
        },
    )
    await session.commit()
    operational_broker.notify(seg.district_code, road_evt.sequence_no)
    await session.refresh(seg)
    return _to_road(seg)


@router.get("/districts/{district_code}/depots", response_model=ListResponse)
async def list_depots(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> ListResponse:
    await _ensure_district_exists(session, district_code)
    rows = (
        await session.execute(
            select(SupplyDepot)
            .where(SupplyDepot.district_code == district_code)
            .order_by(SupplyDepot.code.asc())
        )
    ).scalars().all()
    items = [_to_depot(d) for d in rows]
    return ListResponse(items=items, total=len(items))


@router.get("/settlements/nearby", response_model=ListResponse)
async def find_nearby_settlements(
    lat: float = Query(..., ge=-90.0, le=90.0),
    lon: float = Query(..., ge=-180.0, le=180.0),
    radius_km: float = Query(default=25.0, gt=0.0, le=500.0),
    session: AsyncSession = Depends(get_db_session),
) -> ListResponse:
    """PostGIS geodesic ST_DWithin / ST_Distance search over verified settlements."""
    sql = text(
        """
        SELECT
            code, district_code, name, valley, settlement_type,
            latitude, longitude, elevation_m, population_census_2011,
            provenance, source,
            ROUND((ST_Distance(
                geom::geography,
                ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography
            ) / 1000.0)::numeric, 3) AS distance_km
        FROM settlements
        WHERE ST_DWithin(
            geom::geography,
            ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
            :radius_m
        )
        ORDER BY distance_km ASC
        """
    )
    rows = (
        await session.execute(sql, {"lat": lat, "lon": lon, "radius_m": radius_km * 1000.0})
    ).mappings().all()
    items = [
        NearbySettlementResponse(
            code=row["code"],
            district_code=row["district_code"],
            name=row["name"],
            valley=row["valley"],
            settlement_type=row["settlement_type"],
            latitude=float(row["latitude"]),
            longitude=float(row["longitude"]),
            elevation_m=int(row["elevation_m"]),
            population_census_2011=row["population_census_2011"],
            provenance=DataProvenance(row["provenance"]),
            source=row["source"],
            distance_km=float(row["distance_km"]),
        )
        for row in rows
    ]
    return ListResponse(items=items, total=len(items))


@router.get("/districts/{district_code}/network.geojson")
async def get_district_network_geojson(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """RFC 7946 GeoJSON FeatureCollection exported directly from PostGIS geometries."""
    district = await _ensure_district_exists(session, district_code)

    features: list[dict[str, Any]] = []

    settlement_rows = (
        await session.execute(
            text(
                """
                SELECT code, name, valley, settlement_type, elevation_m, provenance, source,
                       ST_AsGeoJSON(geom) AS geojson
                FROM settlements
                WHERE district_code = :district_code
                ORDER BY code ASC
                """
            ),
            {"district_code": district_code},
        )
    ).mappings().all()
    for row in settlement_rows:
        features.append(
            {
                "type": "Feature",
                "id": row["code"],
                "geometry": json.loads(row["geojson"]),
                "properties": {
                    "layer": "settlement",
                    "code": row["code"],
                    "name": row["name"],
                    "valley": row["valley"],
                    "settlement_type": row["settlement_type"],
                    "elevation_m": int(row["elevation_m"]),
                    "provenance": row["provenance"],
                    "source": row["source"],
                },
            }
        )

    pass_rows = (
        await session.execute(
            text(
                """
                SELECT code, name, highway_ref, is_tunnel, elevation_m,
                       operational_status, status_provenance, provenance, source,
                       ST_AsGeoJSON(geom) AS geojson
                FROM mountain_passes
                WHERE district_code = :district_code
                ORDER BY code ASC
                """
            ),
            {"district_code": district_code},
        )
    ).mappings().all()
    for row in pass_rows:
        features.append(
            {
                "type": "Feature",
                "id": row["code"],
                "geometry": json.loads(row["geojson"]),
                "properties": {
                    "layer": "mountain_pass",
                    "code": row["code"],
                    "name": row["name"],
                    "highway_ref": row["highway_ref"],
                    "is_tunnel": bool(row["is_tunnel"]),
                    "elevation_m": int(row["elevation_m"]),
                    "operational_status": row["operational_status"],
                    "status_provenance": row["status_provenance"],
                    "provenance": row["provenance"],
                    "source": row["source"],
                },
            }
        )

    depot_rows = (
        await session.execute(
            text(
                """
                SELECT code, name, depot_tier, settlement_code, elevation_m, provenance, source,
                       ST_AsGeoJSON(geom) AS geojson
                FROM supply_depots
                WHERE district_code = :district_code
                ORDER BY code ASC
                """
            ),
            {"district_code": district_code},
        )
    ).mappings().all()
    for row in depot_rows:
        features.append(
            {
                "type": "Feature",
                "id": row["code"],
                "geometry": json.loads(row["geojson"]),
                "properties": {
                    "layer": "supply_depot",
                    "code": row["code"],
                    "name": row["name"],
                    "depot_tier": row["depot_tier"],
                    "settlement_code": row["settlement_code"],
                    "elevation_m": int(row["elevation_m"]),
                    "provenance": row["provenance"],
                    "source": row["source"],
                },
            }
        )

    road_rows = (
        await session.execute(
            text(
                """
                SELECT code, name, highway_ref, from_node_code, to_node_code, pass_code,
                       length_km, max_elevation_m, operational_status, status_provenance,
                       provenance, source, ST_AsGeoJSON(geom) AS geojson
                FROM road_segments
                WHERE district_code = :district_code
                ORDER BY code ASC
                """
            ),
            {"district_code": district_code},
        )
    ).mappings().all()
    for row in road_rows:
        features.append(
            {
                "type": "Feature",
                "id": row["code"],
                "geometry": json.loads(row["geojson"]),
                "properties": {
                    "layer": "road_segment",
                    "code": row["code"],
                    "name": row["name"],
                    "highway_ref": row["highway_ref"],
                    "from_node_code": row["from_node_code"],
                    "to_node_code": row["to_node_code"],
                    "pass_code": row["pass_code"],
                    "length_km": round(float(row["length_km"]), 2),
                    "max_elevation_m": int(row["max_elevation_m"]),
                    "operational_status": row["operational_status"],
                    "status_provenance": row["status_provenance"],
                    "provenance": row["provenance"],
                    "source": row["source"],
                },
            }
        )

    return {
        "type": "FeatureCollection",
        "metadata": {
            "district_code": district.code,
            "district_name": district.name,
            "feature_count": len(features),
            "geometry_provenance": DataProvenance.VERIFIED.value,
        },
        "features": features,
    }


@router.get("/districts/{district_code}/offline-pack")
async def get_district_offline_pack(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, Any]:
    """Downloadable district resilience bundle (geography, routes, contacts, weather, tiles)."""
    district = await _ensure_district_exists(session, district_code)
    return await build_district_offline_pack(session, district=district)


@router.get("/districts/{district_code}/connectivity", response_model=RoadConnectivityResponse)
async def get_district_connectivity(
    district_code: str,
    exclude_passes: str | None = Query(
        default=None,
        description="Optional comma-separated pass codes to exclude in reachability evaluation",
    ),
    session: AsyncSession = Depends(get_db_session),
) -> RoadConnectivityResponse:
    await _ensure_district_exists(session, district_code)

    settlements = (
        await session.execute(
            select(Settlement)
            .where(Settlement.district_code == district_code)
            .order_by(Settlement.code.asc())
        )
    ).scalars().all()
    passes = (
        await session.execute(
            select(MountainPass)
            .where(MountainPass.district_code == district_code)
            .order_by(MountainPass.code.asc())
        )
    ).scalars().all()
    roads = (
        await session.execute(
            select(RoadSegment)
            .where(RoadSegment.district_code == district_code)
            .order_by(RoadSegment.code.asc())
        )
    ).scalars().all()
    depots = (
        await session.execute(
            select(SupplyDepot)
            .where(SupplyDepot.district_code == district_code)
            .order_by(SupplyDepot.code.asc())
        )
    ).scalars().all()

    excluded_set = (
        {code.strip() for code in exclude_passes.split(",") if code.strip()}
        if exclude_passes
        else set()
    )

    return analyze_district_connectivity(
        district_code=district_code,
        settlements=list(settlements),
        passes=list(passes),
        road_segments=list(roads),
        depots=list(depots),
        exclude_passes=excluded_set,
    )


@router.get("/districts/{district_code}/dem-grid", response_model=DemGridResponse)
async def get_district_dem(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> DemGridResponse:
    """Return verified AWS Open Data Terrarium elevation grid for 3D terrain rendering."""
    await _ensure_district_exists(session, district_code)
    return await get_district_dem_grid(district_code)
