"""PostGIS ORM models for Visual Emergency Intelligence reports and convergence clusters."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from geoalchemy2 import Geometry
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from frostline.community.models import VERIFICATION_STATUSES_SQL, VerificationStatus
from frostline.db.base import Base
from frostline.db.models import PROVENANCE_VALUES_SQL


class VisualIncidentCategory(StrEnum):
    SNOW_BLOCKED_ROAD = "snow_blocked_road"
    LANDSLIDE_ROCKFALL = "landslide_rockfall"
    AVALANCHE_DEBRIS = "avalanche_debris"
    DAMAGED_BRIDGE_INFRASTRUCTURE = "damaged_bridge_infrastructure"
    FLOODING = "flooding"
    FIRE_SMOKE = "fire_smoke"
    DAMAGED_WATER_INFRASTRUCTURE = "damaged_water_infrastructure"
    OTHER_UNKNOWN = "other_unknown"


class PriorityLevel(StrEnum):
    P0 = "P0"
    P1 = "P1"
    P2 = "P2"
    P3 = "P3"


class InferenceStatus(StrEnum):
    COMPLETED = "completed"
    ABSTAINED = "abstained"
    UNCONFIGURED = "unconfigured"
    FAILED = "failed"


VISUAL_CATEGORIES_SQL = (
    "('snow_blocked_road', 'landslide_rockfall', 'avalanche_debris', "
    "'damaged_bridge_infrastructure', 'flooding', 'fire_smoke', "
    "'damaged_water_infrastructure', 'other_unknown')"
)
PRIORITY_LEVELS_SQL = "priority_level IN ('P0', 'P1', 'P2', 'P3')"
INFERENCE_STATUSES_SQL = (
    "ai_inference_status IN ('completed', 'abstained', 'unconfigured', 'failed')"
)


class VisualIncidentCluster(Base):
    """Spatial-temporal-visual convergence cluster retaining provenance & evolution history."""

    __tablename__ = "visual_incident_clusters"
    __table_args__ = (
        CheckConstraint(f"primary_category IN {VISUAL_CATEGORIES_SQL}", name="primary_cat_valid"),
        CheckConstraint(VERIFICATION_STATUSES_SQL, name="verification_status_valid"),
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint(PRIORITY_LEVELS_SQL, name="priority_level_valid"),
        CheckConstraint(
            "image_storage_backend IN ('local', 's3')",
            name="ck_visual_reports_storage_backend",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    centroid_lat: Mapped[float] = mapped_column(Float, nullable=False)
    centroid_lon: Mapped[float] = mapped_column(Float, nullable=False)
    centroid_geom: Mapped[Any] = mapped_column(
        Geometry(geometry_type="POINT", srid=4326), nullable=False
    )
    primary_category: Mapped[str] = mapped_column(
        String(48), nullable=False, default=VisualIncidentCategory.OTHER_UNKNOWN.value
    )
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=VerificationStatus.UNVERIFIED.value
    )
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="estimated")
    report_count: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    independent_corroboration_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=1
    )
    duplicate_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_criticality_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    priority_level: Mapped[str] = mapped_column(
        String(8), nullable=False, default=PriorityLevel.P3.value
    )
    nearest_road_segment_code: Mapped[str | None] = mapped_column(String(48), nullable=True)
    affected_settlement_codes: Mapped[list[str]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    assigned_responder_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    linked_action_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("operational_actions.id", ondelete="SET NULL"), nullable=True
    )
    evolution_history: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class VisualReport(Base):
    """Individual photographed visual incident report with CV, geospatial, & criticality audit."""

    __tablename__ = "visual_reports"
    __table_args__ = (
        UniqueConstraint(
            "reporter_user_id", "idempotency_key", name="uq_visual_report_idempotency"
        ),
        CheckConstraint(
            f"ai_predicted_category IN {VISUAL_CATEGORIES_SQL}", name="ai_cat_valid"
        ),
        CheckConstraint(
            f"citizen_category IS NULL OR citizen_category IN {VISUAL_CATEGORIES_SQL}",
            name="citizen_cat_valid",
        ),
        CheckConstraint(
            f"verified_category IS NULL OR verified_category IN {VISUAL_CATEGORIES_SQL}",
            name="verified_cat_valid",
        ),
        CheckConstraint(INFERENCE_STATUSES_SQL, name="inference_status_valid"),
        CheckConstraint(VERIFICATION_STATUSES_SQL, name="verification_status_valid"),
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint(PRIORITY_LEVELS_SQL, name="priority_level_valid"),
        CheckConstraint(
            "image_storage_backend IN ('local', 's3')",
            name="ck_visual_reports_storage_backend",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cluster_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("visual_incident_clusters.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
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

    # Geolocation & Capture Metadata
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    geom: Mapped[Any] = mapped_column(Geometry(geometry_type="POINT", srid=4326), nullable=False)
    gps_accuracy_m: Mapped[float | None] = mapped_column(Float, nullable=True)
    gps_permission_granted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    captured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    citizen_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    citizen_category: Mapped[str | None] = mapped_column(String(48), nullable=True)

    # Sanitized Media & Perceptual Similarity
    image_storage_backend: Mapped[str] = mapped_column(
        String(16), nullable=False, default="local", index=True
    )
    image_storage_bucket: Mapped[str | None] = mapped_column(String(128), nullable=True)
    image_kms_key_id: Mapped[str | None] = mapped_column(String(256), nullable=True)
    image_storage_key: Mapped[str] = mapped_column(String(255), nullable=False)
    image_sha256: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    image_dhash: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    image_mime_type: Mapped[str] = mapped_column(String(32), nullable=False, default="image/jpeg")
    image_size_bytes: Mapped[int] = mapped_column(Integer, nullable=False)
    image_width: Mapped[int] = mapped_column(Integer, nullable=False)
    image_height: Mapped[int] = mapped_column(Integer, nullable=False)
    retention_expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)

    # Computer Vision Classification (strictly AI-inferred / advisory)
    ai_inference_status: Mapped[str] = mapped_column(String(24), nullable=False)
    ai_predicted_category: Mapped[str] = mapped_column(String(48), nullable=False)
    ai_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    ai_secondary_categories: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    ai_visual_evidence: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    ai_model_name: Mapped[str] = mapped_column(String(120), nullable=False)
    ai_model_version: Mapped[str] = mapped_column(String(64), nullable=False)
    ai_inferred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ai_abstained: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    ai_uncertainty_reason: Mapped[str | None] = mapped_column(String(400), nullable=True)

    # Deduplication & Convergence
    is_probable_duplicate: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    duplicate_reason: Mapped[str | None] = mapped_column(String(240), nullable=True)
    duplicate_of_report_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("visual_reports.id", ondelete="SET NULL"),
        nullable=True,
    )

    # Deterministic Geospatial Consequence & Provisional Criticality
    geospatial_assessment: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    criticality_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    priority_level: Mapped[str] = mapped_column(
        String(8), nullable=False, default=PriorityLevel.P3.value
    )
    criticality_confidence: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    criticality_insufficient_data: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True
    )
    criticality_breakdown: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )

    # Human Verification & Provenance (AI NEVER promotes these fields)
    verification_status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=VerificationStatus.UNVERIFIED.value
    )
    verified_category: Mapped[str | None] = mapped_column(String(48), nullable=True)
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="estimated")
    verified_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verification_notes: Mapped[str | None] = mapped_column(String(500), nullable=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
