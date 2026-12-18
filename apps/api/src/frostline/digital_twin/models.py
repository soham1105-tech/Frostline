"""Persisted synthetic Winter Digital Twin simulation runs."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Boolean, CheckConstraint, DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from frostline.db.base import Base


class SimulationRun(Base):
    """Immutable record of a synthetic Winter Digital Twin scenario run.

    Database CHECK constraints strictly enforce provenance='synthetic' and is_simulated=true.
    """

    __tablename__ = "simulation_runs"
    __table_args__ = (
        CheckConstraint("provenance = 'synthetic'", name="synthetic_only"),
        CheckConstraint("is_simulated = true", name="is_simulated_true"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    description: Mapped[str | None] = mapped_column(String(500), nullable=True)
    scenario_hash: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    parameters: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    baseline_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    scenario_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    diff_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    settlement_results: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="synthetic")
    is_simulated: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
