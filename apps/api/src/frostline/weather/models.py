"""Append-only weather snapshot ORM model."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from frostline.db.base import Base
from frostline.db.models import PROVENANCE_VALUES_SQL


class WeatherSnapshot(Base):
    """Immutable historical record of fetched meteorological data.

    Open-Meteo outputs are explicitly stored with observation_type='model_forecast'
    (never misrepresented as physical ground-station measurements).
    """

    __tablename__ = "weather_snapshots"
    __table_args__ = (
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint(
            "observation_type IN ('model_forecast', 'ground_station_observation')",
            name="observation_type_valid",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    settlement_code: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("settlements.code", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    provider: Mapped[str] = mapped_column(String(48), nullable=False, default="open-meteo")
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="live")
    observation_type: Mapped[str] = mapped_column(
        String(32), nullable=False, default="model_forecast"
    )
    forecast_horizon_hours: Mapped[int] = mapped_column(Integer, nullable=False, default=72)
    dem_elevation_m: Mapped[float | None] = mapped_column(Float, nullable=True)

    temperature_c: Mapped[float] = mapped_column(Float, nullable=False)
    apparent_temperature_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    snowfall_cm: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    snow_depth_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    precipitation_mm: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    wind_speed_kmh: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    wind_gusts_kmh: Mapped[float | None] = mapped_column(Float, nullable=True)
    freezing_level_m: Mapped[float | None] = mapped_column(Float, nullable=True)

    next_24h_snowfall_cm: Mapped[float | None] = mapped_column(Float, nullable=True)
    next_24h_min_temp_c: Mapped[float | None] = mapped_column(Float, nullable=True)
    next_72h_snowfall_cm: Mapped[float | None] = mapped_column(Float, nullable=True)

    valid_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    fetched_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, index=True, default=lambda: datetime.now(UTC)
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    raw_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
