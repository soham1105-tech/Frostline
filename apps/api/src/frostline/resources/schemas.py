"""Pydantic schemas for demographics, survival resources, priorities, and depot staging."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, model_validator

from frostline.core.provenance import DataProvenance
from frostline.resources.models import CATEGORY_CANONICAL_UNITS, ResourceCategory


class DemographicsUpsertRequest(BaseModel):
    total_population: int = Field(..., gt=0, le=500000)
    households: int = Field(..., gt=0, le=200000)
    elderly_count: int = Field(default=0, ge=0)
    children_under_5_count: int = Field(default=0, ge=0)
    persons_with_disabilities_count: int = Field(default=0, ge=0)
    pregnant_or_lactating_count: int = Field(default=0, ge=0)
    chronic_medical_dependent_count: int = Field(default=0, ge=0)
    provenance: DataProvenance
    source: str = Field(..., min_length=3, max_length=255)

    @model_validator(mode="after")
    def validate_population_bounds(self) -> DemographicsUpsertRequest:
        for field_name in (
            "elderly_count",
            "children_under_5_count",
            "persons_with_disabilities_count",
            "pregnant_or_lactating_count",
            "chronic_medical_dependent_count",
        ):
            val = getattr(self, field_name)
            if val > self.total_population:
                raise ValueError(f"{field_name} ({val}) cannot exceed total_population.")
        if self.elderly_count + self.children_under_5_count > self.total_population:
            raise ValueError(
                "elderly_count + children_under_5_count cannot exceed total_population."
            )
        return self


class DemographicsResponse(BaseModel):
    settlement_code: str
    district_code: str
    total_population: int
    households: int
    elderly_count: int
    children_under_5_count: int
    persons_with_disabilities_count: int
    pregnant_or_lactating_count: int
    chronic_medical_dependent_count: int
    vulnerable_total: int
    provenance: DataProvenance
    source: str
    recorded_at: datetime


class InventoryItemInput(BaseModel):
    category: ResourceCategory
    quantity: float = Field(..., ge=0.0, le=1e9)
    unit: str = Field(..., min_length=1, max_length=32)

    @model_validator(mode="after")
    def validate_canonical_unit(self) -> InventoryItemInput:
        expected = CATEGORY_CANONICAL_UNITS[self.category]
        if self.unit != expected:
            raise ValueError(
                f"Unit for '{self.category.value}' must be '{expected}', got '{self.unit}'."
            )
        return self


class InventoryBatchUpsertRequest(BaseModel):
    items: list[InventoryItemInput] = Field(..., min_length=1, max_length=4)
    provenance: DataProvenance
    source: str = Field(..., min_length=3, max_length=255)
    reason: str | None = Field(default=None, max_length=255)


class InventoryRecordResponse(BaseModel):
    target_code: str
    category: ResourceCategory
    quantity: float
    unit: str
    provenance: DataProvenance
    source: str
    recorded_at: datetime


class CategorySurvivalAssessment(BaseModel):
    category: ResourceCategory
    unit: str
    current_quantity: float | None
    inventory_provenance: DataProvenance | None
    inventory_recorded_at: datetime | None
    daily_burn_rate: float | None
    thermal_multiplier: float
    days_of_supply_remaining: float | None
    shortage_status: str
    estimated_critical_at: datetime | None
    estimated_depletion_at: datetime | None
    freeze_risk: bool
    formula_note: str


class SettlementSurvivalResponse(BaseModel):
    settlement_code: str
    settlement_name: str
    district_code: str
    overall_status: str
    min_days_of_supply: float | None
    ambient_temp_c: float | None
    weather_provenance: DataProvenance | None
    demographics_provenance: DataProvenance | None
    provenance: DataProvenance = DataProvenance.ESTIMATED
    missing_inputs: list[str]
    data_limitations: list[str]
    assumptions: dict[str, Any]
    categories: list[CategorySurvivalAssessment]
    evaluated_at: datetime


class SettlementPriorityItem(BaseModel):
    rank: int
    settlement_code: str
    settlement_name: str
    valley: str
    priority_score: float
    isolation_risk_score: float
    min_days_of_supply: float | None
    overall_survival_status: str
    total_population: int | None
    vulnerable_population_count: int | None
    vulnerable_breakdown: dict[str, int] | None
    priority_factors: dict[str, float]
    data_limitations: list[str]
    provenance: DataProvenance = DataProvenance.ESTIMATED


class DistrictPrioritiesResponse(BaseModel):
    district_code: str
    evaluated_at: datetime
    weights: dict[str, float]
    items: list[SettlementPriorityItem]


class StagingRecommendationItem(BaseModel):
    settlement_code: str
    settlement_name: str
    priority_score: float
    category: ResourceCategory
    unit: str
    deficit_quantity: float
    recommended_quantity: float
    unmet_quantity: float
    source_depot_code: str | None
    source_depot_name: str | None
    route_passable: bool
    route_distance_km: float | None
    route_nodes: list[str]
    action_note: str


class DepotStagingPlanResponse(BaseModel):
    district_code: str
    target_days_coverage: float
    evaluated_at: datetime
    decision_status: str = "recommendation_only"
    requires_human_approval: bool = True
    advisory_notice: str
    provenance: DataProvenance = DataProvenance.ESTIMATED
    closed_passes: list[str]
    recommendations: list[StagingRecommendationItem]
