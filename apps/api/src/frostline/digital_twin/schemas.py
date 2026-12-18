"""Pydantic schemas for Winter Digital Twin scenarios and multi-scenario comparisons."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from frostline.resources.models import ResourceCategory


class PrepositionedSupplyInput(BaseModel):
    settlement_code: str = Field(..., min_length=2, max_length=40)
    category: ResourceCategory
    added_quantity: float = Field(..., gt=0.0, le=1e8)


class SimulationScenarioRequest(BaseModel):
    district_code: str = Field(default="IN-HP-LS", min_length=2, max_length=32)
    name: str = Field(..., min_length=3, max_length=160)
    description: str | None = Field(default=None, max_length=500)
    duration_hours: int = Field(default=72, ge=24, le=168)
    snowfall_24h_cm_override: float | None = Field(default=None, ge=0.0, le=200.0)
    temperature_delta_c: float = Field(default=0.0, ge=-35.0, le=15.0)
    wind_gusts_kmh_override: float | None = Field(default=None, ge=0.0, le=180.0)
    closed_pass_codes: list[str] = Field(default_factory=list)
    closed_road_codes: list[str] = Field(default_factory=list)
    prepositioned_supplies: list[PrepositionedSupplyInput] = Field(default_factory=list)


class SimulationTimestepMetric(BaseModel):
    day: int
    hour: int
    simulated_temp_c: float
    cumulative_snowfall_cm: float
    min_days_of_supply_remaining: float | None
    critical_categories: list[str]


class SettlementSimulationResult(BaseModel):
    settlement_code: str
    settlement_name: str
    valley: str
    baseline_risk_score: float
    scenario_risk_score: float
    risk_score_delta: float
    baseline_risk_band: str
    scenario_risk_band: str
    baseline_reachable: bool
    scenario_reachable: bool
    baseline_min_days_of_supply: float | None
    scenario_min_days_of_supply: float | None
    min_days_of_supply_delta: float | None
    projected_critical_breach_hour: int | None
    timesteps: list[SimulationTimestepMetric]


class SimulationRunResponse(BaseModel):
    id: uuid.UUID
    district_code: str
    name: str
    description: str | None
    scenario_hash: str
    provenance: Literal["synthetic"] = "synthetic"
    is_simulated: Literal[True] = True
    parameters: dict[str, Any]
    baseline_summary: dict[str, Any]
    scenario_summary: dict[str, Any]
    diff_summary: dict[str, Any]
    settlement_results: list[SettlementSimulationResult]
    created_at: datetime


class ScenarioComparisonSummary(BaseModel):
    run_id: str
    name: str
    scenario_hash: str
    duration_hours: int
    newly_isolated_count: int
    newly_critical_risk_count: int
    newly_critical_shortage_count: int
    mean_risk_score_delta: float


class ScenarioComparisonResponse(BaseModel):
    district_code: str
    provenance: Literal["synthetic"] = "synthetic"
    is_simulated: Literal[True] = True
    scenarios: list[ScenarioComparisonSummary]
    settlement_comparison: list[dict[str, Any]]
