"""PostGIS ORM models for community field reports and peer validations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from frostline.db.base import Base
from frostline.db.models import PROVENANCE_VALUES_SQL


class ReportCategory(StrEnum):
    BLOCKED_ROAD = "blocked_road"
    SNOWFALL_HAZARD = "snowfall_hazard"
    INFRASTRUCTURE_DAMAGE = "infrastructure_damage"
    FOOD_SHORTAGE = "food_shortage"
    WATER_SHORTAGE = "water_shortage"
    FUEL_SHORTAGE = "fuel_shortage"
    MEDICINE_SHORTAGE = "medicine_shortage"
    EMERGENCY_ASSISTANCE = "emergency_assistance"


class ReportSeverity(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class VerificationStatus(StrEnum):
    UNVERIFIED = "unverified"
    COMMUNITY_CORROBORATED = "community_corroborated"
    RESPONDER_VERIFIED = "responder_verified"
    REJECTED = "rejected"


REPORT_CATEGORIES_SQL = (
    "category IN ('blocked_road', 'snowfall_hazard', 'infrastructure_damage', "
    "'food_shortage', 'water_shortage', 'fuel_shortage', 'medicine_shortage', "
    "'emergency_assistance')"
)
REPORT_SEVERITIES_SQL = "severity IN ('low', 'medium', 'high', 'critical')"
VERIFICATION_STATUSES_SQL = (
    "verification_status IN ('unverified', 'community_corroborated', "
    "'responder_verified', 'rejected')"
)


class CommunityReport(Base):
    """Citizen or field report with idempotent offline replay and verification workflow."""

    __tablename__ = "community_reports"
    __table_args__ = (
        UniqueConstraint(
            "reporter_user_id", "idempotency_key", name="uq_community_report_idempotency"
        ),
        CheckConstraint(REPORT_CATEGORIES_SQL, name="category_valid"),
        CheckConstraint(REPORT_SEVERITIES_SQL, name="severity_valid"),
        CheckConstraint(VERIFICATION_STATUSES_SQL, name="verification_status_valid"),
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    settlement_code: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("settlements.code", ondelete="SET NULL"), nullable=True, index=True
    )
    reporter_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    severity: Mapped[str] = mapped_column(String(20), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    geom: Mapped[Any] = mapped_column(Geometry(geometry_type="POINT", srid=4326), nullable=False)
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=VerificationStatus.UNVERIFIED.value
    )
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="estimated")
    confirm_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    deny_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    possible_duplicate_of_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("community_reports.id", ondelete="SET NULL"),
        nullable=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    verified_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    client_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class ReportValidation(Base):
    __tablename__ = "report_validations"
    __table_args__ = (
        UniqueConstraint("report_id", "user_id", name="uq_report_validation_user"),
        CheckConstraint("vote IN ('confirm', 'deny')", name="vote_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    report_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("community_reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    vote: Mapped[str] = mapped_column(String(16), nullable=False)
    note: Mapped[str | None] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class CommunityMessage(Base):
    """Two-way district/area messaging between officers (commander/responder) and citizens."""

    __tablename__ = "community_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    settlement_code: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("settlements.code", ondelete="SET NULL"), nullable=True, index=True
    )
    sender_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    sender_name: Mapped[str] = mapped_column(String(160), nullable=False)
    sender_role: Mapped[str] = mapped_column(String(32), nullable=False)
    recipient_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True
    )
    message_text: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
