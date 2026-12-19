"""Typed Pydantic schemas for Stage 7 Emergency Intelligence & Geospatial Analytics."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from frostline.core.provenance import DataProvenance


class IntelligenceFactor(BaseModel):
    factor: str
    weight: float
    raw_score_0_100: float
    weighted_contribution: float
    data_available: bool
    explanation: str


class BlockedRoadDetectionItem(BaseModel):
    segment_code: str
    segment_name: str
    highway_ref: str
    from_node_code: str
    to_node_code: str
    pass_code: str | None
    official_status: str
    detection_state: Literal[
        "confirmed_blocked",
        "confirmed_restricted",
        "suspected_blocked_unverified",
        "passable_or_unknown",
    ]
    is_bridge_corridor: bool
    matched_report_count: int
    matched_visual_cluster_count: int
    corroborated_report_count: int
    nearest_report_distance_m: float | None
    evidence_summary: str
    provenance: DataProvenance
    requires_field_verification: bool


class EvacuationRouteOption(BaseModel):
    rank: int
    destination_code: str
    destination_name: str
    destination_type: Literal["supply_depot_hub", "tunnel_exit", "target_settlement"]
    is_primary: bool
    node_codes: list[str]
    segment_codes: list[str]
    passes_traversed: list[str]
    restricted_segments: list[str]
    suspected_blocked_segments: list[str]
    total_distance_km: float
    detour_delta_km: float
    max_elevation_m: int
    estimated_travel_minutes: float
    route_risk_score: float
    route_status: Literal["passable", "restricted_caution", "suspected_hazard"]
    explanation: str


class SettlementEvacuationPlanResponse(BaseModel):
    district_code: str
    origin_settlement_code: str
    origin_settlement_name: str
    origin_valley: str
    origin_elevation_m: int
    evaluated_at: datetime
    avoid_suspected_blockages: bool
    evacuation_feasibility: Literal[
        "direct_passable",
        "detour_only",
        "restricted_caution",
        "airlift_or_clearance_required",
    ]
    primary_route: EvacuationRouteOption | None
    alternative_routes: list[EvacuationRouteOption]
    blocked_corridors_affecting_origin: list[str]
    provenance: DataProvenance = DataProvenance.ESTIMATED
    assumptions: list[str]
    data_limitations: list[str]
    requires_human_approval: bool = True
    advisory_notice: str


class PrioritisedEmergencyItem(BaseModel):
    rank: int
    source_type: Literal["community_report", "visual_cluster"]
    source_id: uuid.UUID
    district_code: str
    title: str
    raw_category: str
    unified_hazard_class: Literal[
        "life_safety_rescue",
        "avalanche_slide",
        "corridor_blockage",
        "infrastructure_failure",
        "survival_shortage",
        "severe_weather_hazard",
    ]
    verification_status: str
    provenance: DataProvenance
    priority_score: float
    priority_tier: Literal["P0", "P1", "P2", "P3"]
    confidence: float
    latitude: float
    longitude: float
    nearest_settlement_code: str | None
    nearest_settlement_name: str | None
    nearest_road_segment_code: str | None
    corridor_is_bridge: bool
    estimated_exposed_population: int | None
    exposure_basis: Literal["verified_demographics", "census_2011_fallback", "unavailable"]
    corroboration_count: int
    created_at: datetime
    factors: list[IntelligenceFactor]
    recommended_action: str
    requires_human_approval: bool = True
    data_limitations: list[str]


class PrioritisedEmergencyQueueResponse(BaseModel):
    district_code: str
    methodology_version: str
    evaluated_at: datetime
    weights: dict[str, float]
    total_incidents: int
    p0_count: int
    p1_count: int
    p2_count: int
    p3_count: int
    requires_human_approval: bool = True
    advisory_notice: str
    items: list[PrioritisedEmergencyItem]


class SettlementGeospatialRiskItem(BaseModel):
    settlement_code: str
    settlement_name: str
    valley: str
    latitude: float
    longitude: float
    elevation_m: int
    composite_geospatial_risk_score: float
    risk_band: Literal["low", "moderate", "high", "critical"]
    isolation_risk_score: float
    active_incidents_within_10km: int
    high_priority_incidents_within_10km: int
    suspected_corridor_blockages: int
    confirmed_corridor_blockages: int
    evacuation_feasibility: Literal[
        "direct_passable",
        "detour_only",
        "restricted_caution",
        "airlift_or_clearance_required",
    ]
    primary_evacuation_hub: str | None
    primary_evacuation_km: float | None
    alternative_route_count: int
    exposed_population: int | None
    vulnerable_population: int | None
    vulnerable_share_pct: float | None
    exposure_basis: Literal["verified_demographics", "census_2011_fallback", "unavailable"]
    exposure_provenance: DataProvenance
    risk_radius_m: int
    key_risk_drivers: list[str]
    data_limitations: list[str]


class EnhancedResourceAllocationItem(BaseModel):
    rank: int
    settlement_code: str
    settlement_name: str
    valley: str
    category: str
    unit: str
    allocation_urgency_score: float
    priority_tier: Literal["P0", "P1", "P2", "P3"]
    deficit_quantity: float
    recommended_quantity: float
    unmet_quantity: float
    source_depot_code: str | None
    source_depot_name: str | None
    dispatch_mode: Literal[
        "ground_convoy",
        "detour_convoy",
        "clearance_then_convoy",
        "airlift_review_required",
    ]
    route_passable: bool
    route_distance_km: float | None
    estimated_travel_minutes: float | None
    route_nodes: list[str]
    route_segments: list[str]
    active_incident_severity_boost: float
    score_factors: list[IntelligenceFactor]
    action_note: str
    decision_status: Literal["recommendation_only"] = "recommendation_only"
    requires_human_approval: bool = True


class EnhancedResourceAllocationResponse(BaseModel):
    district_code: str
    methodology_version: str
    target_days_coverage: float
    avoid_suspected_blockages: bool
    evaluated_at: datetime
    weights: dict[str, float]
    decision_status: Literal["recommendation_only"] = "recommendation_only"
    requires_human_approval: bool = True
    advisory_notice: str
    provenance: DataProvenance = DataProvenance.ESTIMATED
    total_recommendations: int
    unmet_critical_count: int
    items: list[EnhancedResourceAllocationItem]


class DistrictGeospatialIntelligenceResponse(BaseModel):
    district_code: str
    evaluated_at: datetime
    methodology_version: str
    deterministic_offline_capable: bool = True
    requires_human_approval: bool = True
    advisory_notice: str
    total_verified_or_census_population_exposed: int
    verified_population_settlements: int
    census_fallback_settlements: int
    confirmed_blocked_roads: int
    suspected_blocked_roads: int
    cut_off_settlements: int
    blocked_roads: list[BlockedRoadDetectionItem]
    settlement_risk_zones: list[SettlementGeospatialRiskItem]
    prioritised_incidents: PrioritisedEmergencyQueueResponse
    resource_allocations: EnhancedResourceAllocationResponse
    assumptions: list[str]


class ApproveRecommendationDraftRequest(BaseModel):
    settlement_code: str = Field(min_length=2, max_length=40)
    recommendation_type: Literal["evacuation_corridor", "resource_staging", "incident_triage"]
    title: str = Field(min_length=5, max_length=200)
    rationale: str = Field(min_length=5, max_length=1000)
    priority: Literal["P0", "P1", "P2", "P3"] = "P1"
    source_reference: str | None = Field(default=None, max_length=120)
    estimated_quantity_note: str | None = Field(default=None, max_length=200)


class ApproveRecommendationDraftResponse(BaseModel):
    action_id: uuid.UUID
    district_code: str
    settlement_code: str
    status: str
    title: str
    requires_dispatch_approval: bool = True
    audit_recorded: bool = True
    advisory_notice: str
