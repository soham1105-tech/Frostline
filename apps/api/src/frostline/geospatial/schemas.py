"""Pydantic schemas for geospatial catalog, spatial search, GeoJSON, and connectivity."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from frostline.core.provenance import DataProvenance
from frostline.geospatial.models import OperationalStatus


class DistrictSummaryResponse(BaseModel):
    code: str
    region_code: str
    region_name: str
    name: str
    headquarters: str
    min_elevation_m: int
    max_elevation_m: int
    is_active: bool
    provenance: DataProvenance
    source: str


class SettlementResponse(BaseModel):
    code: str
    district_code: str
    name: str
    valley: str
    settlement_type: str
    latitude: float
    longitude: float
    elevation_m: int
    population_census_2011: int | None
    provenance: DataProvenance
    source: str


class NearbySettlementResponse(SettlementResponse):
    distance_km: float


class MountainPassResponse(BaseModel):
    code: str
    district_code: str
    name: str
    highway_ref: str
    is_tunnel: bool
    latitude: float
    longitude: float
    elevation_m: int
    operational_status: OperationalStatus
    status_provenance: DataProvenance | None
    status_source: str | None
    status_updated_at: datetime | None
    provenance: DataProvenance
    source: str


class SupplyDepotResponse(BaseModel):
    code: str
    district_code: str
    settlement_code: str
    name: str
    depot_tier: str
    latitude: float
    longitude: float
    elevation_m: int
    provenance: DataProvenance
    source: str


class RoadSegmentResponse(BaseModel):
    code: str
    district_code: str
    name: str
    highway_ref: str
    from_node_type: str
    from_node_code: str
    to_node_type: str
    to_node_code: str
    pass_code: str | None
    length_km: float
    max_elevation_m: int
    operational_status: OperationalStatus
    status_provenance: DataProvenance | None
    status_source: str | None
    status_updated_at: datetime | None
    provenance: DataProvenance
    source: str


class OperationalStatusUpdateRequest(BaseModel):
    operational_status: OperationalStatus
    status_provenance: DataProvenance
    status_source: str = Field(min_length=3, max_length=255)


class SettlementAccessMetrics(BaseModel):
    settlement_code: str
    settlement_name: str
    valley: str
    reachable_from_any_depot: bool
    nearest_depot_code: str | None
    distance_to_depot_km: float | None
    shortest_path_nodes: list[str]
    degree: int


class RoadConnectivityResponse(BaseModel):
    district_code: str
    provenance: DataProvenance = DataProvenance.ESTIMATED
    node_count: int
    edge_count: int
    connected_components: int
    closed_passes: list[str]
    closed_segments: list[str]
    articulation_points: list[str]
    bridge_segments: list[str]
    isolated_settlements: list[str]
    settlement_access: list[SettlementAccessMetrics]


class ListResponse(BaseModel):
    items: list[Any]
    total: int
