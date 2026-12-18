"""Pydantic schemas for Winter Isolation Risk Engine and explainability."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel

from frostline.core.provenance import DataProvenance


class FactorContribution(BaseModel):
    factor: str
    weight: float
    raw_score_0_100: float
    weighted_contribution: float
    data_available: bool
    input_provenance: DataProvenance | None
    explanation: str


class SettlementIsolationResponse(BaseModel):
    settlement_code: str
    settlement_name: str
    district_code: str
    valley: str
    elevation_m: int
    risk_score: float
    risk_band: str
    isolation_likelihood: str
    confidence: float
    provenance: DataProvenance = DataProvenance.ESTIMATED
    factor_contributions: list[FactorContribution]
    critical_road_dependencies: list[str]
    data_limitations: list[str]
    weather_freshness: str
    evaluated_at: datetime


class DistrictIsolationResponse(BaseModel):
    district_code: str
    evaluated_at: datetime
    persisted: bool
    methodology_version: str
    weights: dict[str, float]
    items: list[SettlementIsolationResponse]


class IsolationMethodologyResponse(BaseModel):
    methodology_version: str
    weights: dict[str, float]
    risk_bands: dict[str, float]
    survival_thresholds_days: dict[str, float]
    survival_baselines: dict[str, Any]
    decision_boundary: str
