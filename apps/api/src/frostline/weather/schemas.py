"""Pydantic schemas for weather sync, freshness status, and history."""

from __future__ import annotations

import uuid
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field

from frostline.core.provenance import DataProvenance


class FreshnessStatus(StrEnum):
    FRESH = "fresh"
    STALE = "stale"
    EXPIRED = "expired"
    UNAVAILABLE = "unavailable"


class WeatherSyncRequest(BaseModel):
    district_code: str = Field(default="IN-HP-LS", min_length=2, max_length=32)
    settlement_codes: list[str] | None = None


class WeatherSyncErrorItem(BaseModel):
    settlement_code: str
    error: str


class WeatherSyncResponse(BaseModel):
    district_code: str
    synced_count: int
    failed_count: int
    synced_settlements: list[str]
    errors: list[WeatherSyncErrorItem]
    synced_at: datetime
    skipped_locked: bool = False
    stale_settlements_count: int = 0


class ScheduledWeatherSyncResponse(BaseModel):
    trigger_source: str
    active_districts_count: int
    total_synced: int
    total_failed: int
    total_skipped_locked: int
    total_stale_settlements: int
    executed_at: datetime
    districts: list[WeatherSyncResponse]


class WeatherSnapshotResponse(BaseModel):
    id: uuid.UUID
    district_code: str
    settlement_code: str
    provider: str
    provenance: DataProvenance
    observation_type: str
    is_forecast: bool
    forecast_horizon_hours: int
    dem_elevation_m: float | None
    temperature_c: float
    apparent_temperature_c: float | None
    snowfall_cm: float
    snow_depth_m: float | None
    precipitation_mm: float
    wind_speed_kmh: float
    wind_gusts_kmh: float | None
    freezing_level_m: float | None
    next_24h_snowfall_cm: float | None
    next_24h_min_temp_c: float | None
    next_72h_snowfall_cm: float | None
    valid_at: datetime
    fetched_at: datetime
    expires_at: datetime


class SettlementLatestWeatherResponse(BaseModel):
    settlement_code: str
    settlement_name: str
    valley: str
    elevation_m: int
    freshness_status: FreshnessStatus
    age_minutes: float | None
    latest_snapshot: WeatherSnapshotResponse | None


class DistrictWeatherLatestResponse(BaseModel):
    district_code: str
    checked_at: datetime
    fresh_threshold_minutes: int
    stale_threshold_minutes: int
    items: list[SettlementLatestWeatherResponse]


class WeatherHistoryResponse(BaseModel):
    settlement_code: str
    items: list[WeatherSnapshotResponse]
    total: int
