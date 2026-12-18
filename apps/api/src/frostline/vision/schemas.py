"""Typed Pydantic schemas for Visual Emergency Intelligence."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from frostline.community.models import VerificationStatus
from frostline.core.provenance import DataProvenance
from frostline.vision.models import InferenceStatus, PriorityLevel, VisualIncidentCategory


class SecondaryCategoryScore(BaseModel):
    category: VisualIncidentCategory
    confidence: float = Field(..., ge=0.0, le=1.0)


class VisionClassificationResult(BaseModel):
    inference_status: InferenceStatus
    predicted_category: VisualIncidentCategory
    confidence: float = Field(..., ge=0.0, le=1.0)
    secondary_categories: list[SecondaryCategoryScore] = Field(default_factory=list)
    visual_evidence: list[str] = Field(default_factory=list)
    model_name: str
    model_version: str
    inferred_at: datetime
    abstained: bool
    uncertainty_reason: str | None = None
    is_validated_himalayan_classifier: bool = False


class VisionStatusResponse(BaseModel):
    provider: str
    status: Literal["configured", "unconfigured"]
    model_name: str
    model_version: str
    abstention_threshold: float
    taxonomy: list[str]
    criticality_weights: dict[str, float]
    provisional_notice: str
    readiness_note: str


class AffectedSettlementSummary(BaseModel):
    settlement_code: str
    settlement_name: str
    valley: str
    impact_type: Literal["isolated_from_depots", "detour_increased", "corridor_adjacent"]
    baseline_depot_km: float | None = None
    disrupted_depot_km: float | None = None
    verified_population: int | None = None
    verified_vulnerable_population: int | None = None
    min_days_of_supply: float | None = None


class GeospatialConsequenceAssessment(BaseModel):
    nearest_road_segment_code: str | None = None
    nearest_road_segment_name: str | None = None
    nearest_road_highway_ref: str | None = None
    distance_to_road_m: float | None = None
    within_road_corridor: bool = False
    nearest_pass_code: str | None = None
    nearest_pass_name: str | None = None
    distance_to_pass_m: float | None = None
    nearest_settlement_code: str | None = None
    nearest_settlement_name: str | None = None
    distance_to_settlement_m: float | None = None
    is_bridge_corridor: bool = False
    alternative_route_available: bool | None = None
    newly_isolated_settlements: list[str] = Field(default_factory=list)
    affected_settlements: list[AffectedSettlementSummary] = Field(default_factory=list)
    nearest_reachable_depot_code: str | None = None
    nearest_reachable_depot_name: str | None = None
    nearest_depot_distance_km: float | None = None
    weather_context: dict[str, Any] = Field(default_factory=dict)
    total_verified_population_exposed: int | None = None
    total_verified_vulnerable_exposed: int | None = None
    missing_inputs: list[str] = Field(default_factory=list)
    data_limitations: list[str] = Field(default_factory=list)


class CriticalityFactorScore(BaseModel):
    factor: str
    weight: float
    raw_score: float
    weighted_contribution: float
    data_available: bool
    explanation: str


class CriticalityAssessment(BaseModel):
    methodology_version: str
    score: float = Field(..., ge=0.0, le=100.0)
    priority_level: PriorityLevel
    priority_label: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    insufficient_data: bool
    provisional_decision_support: bool = True
    clinically_validated: bool = False
    advisory_notice: str
    factors: list[CriticalityFactorScore]
    missing_inputs: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)


class VisualReportResponse(BaseModel):
    id: uuid.UUID
    cluster_id: uuid.UUID
    district_code: str
    settlement_code: str | None
    reporter_user_id: uuid.UUID
    idempotency_key: str
    latitude: float
    longitude: float
    gps_accuracy_m: float | None
    gps_permission_granted: bool
    captured_at: datetime
    citizen_description: str | None
    citizen_category: VisualIncidentCategory | None
    image_url: str
    image_sha256: str
    image_dhash: str
    image_width: int
    image_height: int
    image_size_bytes: int
    retention_expires_at: datetime
    classification: VisionClassificationResult
    is_probable_duplicate: bool
    duplicate_reason: str | None
    duplicate_of_report_id: uuid.UUID | None
    geospatial_assessment: GeospatialConsequenceAssessment
    criticality: CriticalityAssessment
    verification_status: VerificationStatus
    verified_category: VisualIncidentCategory | None
    provenance: DataProvenance
    verified_by_user_id: uuid.UUID | None
    verified_at: datetime | None
    verification_notes: str | None
    version: int
    created_at: datetime
    updated_at: datetime
    idempotent_replay: bool = False


class ClusterEvolutionEvent(BaseModel):
    timestamp: str
    event_type: str
    summary: str
    actor_role: str


class VisualClusterResponse(BaseModel):
    id: uuid.UUID
    district_code: str
    centroid_lat: float
    centroid_lon: float
    primary_category: VisualIncidentCategory
    verification_status: VerificationStatus
    provenance: DataProvenance
    report_count: int
    independent_corroboration_count: int
    duplicate_count: int
    max_criticality_score: float
    priority_level: PriorityLevel
    nearest_road_segment_code: str | None
    affected_settlement_codes: list[str]
    assigned_responder_id: uuid.UUID | None
    linked_action_id: uuid.UUID | None
    evolution_history: list[ClusterEvolutionEvent]
    version: int
    created_at: datetime
    updated_at: datetime
    reports: list[VisualReportResponse] = Field(default_factory=list)


class VisualReportVerifyRequest(BaseModel):
    verification_status: Literal["responder_verified", "rejected"]
    verified_category: VisualIncidentCategory | None = None
    expected_version: int = Field(..., ge=1)
    notes: str | None = Field(default=None, max_length=500)
    create_operational_action: bool = False
    action_title: str | None = Field(default=None, min_length=4, max_length=200)


class VisualClusterAssignRequest(BaseModel):
    responder_user_id: uuid.UUID
    expected_version: int = Field(..., ge=1)
    note: str | None = Field(default=None, max_length=300)


class VerifiedDatasetSample(BaseModel):
    report_id: uuid.UUID
    district_code: str
    image_sha256: str
    image_dhash: str
    verified_category: VisualIncidentCategory
    ai_predicted_category: VisualIncidentCategory
    ai_confidence: float
    ai_model_name: str
    ai_model_version: str
    verified_at: datetime


class DatasetExportResponse(BaseModel):
    district_code: str
    exported_at: datetime
    sample_count: int
    privacy_notice: str
    samples: list[VerifiedDatasetSample]
