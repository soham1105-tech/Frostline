"""Persisted explainable winter isolation risk assessment snapshots."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from frostline.db.base import Base
from frostline.db.models import PROVENANCE_VALUES_SQL


class IsolationAssessment(Base):
    __tablename__ = "isolation_assessments"
    __table_args__ = (CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),)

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
    risk_score: Mapped[float] = mapped_column(Float, nullable=False)
    risk_band: Mapped[str] = mapped_column(String(20), nullable=False)
    isolation_likelihood: Mapped[str] = mapped_column(String(20), nullable=False)
    confidence: Mapped[float] = mapped_column(Float, nullable=False)
    factor_contributions: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False)
    critical_road_dependencies: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    data_limitations: Mapped[list[str]] = mapped_column(JSONB, nullable=False)
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="estimated")
    evaluated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    evaluated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
