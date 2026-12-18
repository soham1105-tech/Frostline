"""Visual Emergency Intelligence: visual_incident_clusters and visual_reports.

Revision ID: 20261217_0007
Revises: 20261217_0006
Create Date: 2026-12-17 12:25:00
"""

from __future__ import annotations

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261217_0007"
down_revision: str | Sequence[str] | None = "20261217_0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROVENANCE_CHECK = "provenance IN ('live', 'verified', 'estimated', 'synthetic')"
_VERIFICATION_CHECK = (
    "verification_status IN ('unverified', 'community_corroborated', "
    "'responder_verified', 'rejected')"
)
_CATEGORIES = (
    "('snow_blocked_road', 'landslide_rockfall', 'avalanche_debris', "
    "'damaged_bridge_infrastructure', 'flooding', 'fire_smoke', "
    "'damaged_water_infrastructure', 'other_unknown')"
)
_PRIORITY_CHECK = "priority_level IN ('P0', 'P1', 'P2', 'P3')"
_INFERENCE_CHECK = "ai_inference_status IN ('completed', 'abstained', 'unconfigured', 'failed')"


def upgrade() -> None:
    op.create_table(
        "visual_incident_clusters",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "district_code",
            sa.String(length=32),
            sa.ForeignKey("districts.code", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("centroid_lat", sa.Float(), nullable=False),
        sa.Column("centroid_lon", sa.Float(), nullable=False),
        sa.Column(
            "centroid_geom",
            geoalchemy2.Geometry(geometry_type="POINT", srid=4326),
            nullable=False,
        ),
        sa.Column("primary_category", sa.String(length=48), nullable=False),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("report_count", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "independent_corroboration_count", sa.Integer(), nullable=False, server_default="1"
        ),
        sa.Column("duplicate_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_criticality_score", sa.Float(), nullable=False, server_default="0"),
        sa.Column("priority_level", sa.String(length=8), nullable=False, server_default="P3"),
        sa.Column("nearest_road_segment_code", sa.String(length=48), nullable=True),
        sa.Column(
            "affected_settlement_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "assigned_responder_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "linked_action_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("operational_actions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "evolution_history",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(f"primary_category IN {_CATEGORIES}", name="primary_cat_valid"),
        sa.CheckConstraint(_VERIFICATION_CHECK, name="verification_status_valid"),
        sa.CheckConstraint(_PROVENANCE_CHECK, name="provenance_valid"),
        sa.CheckConstraint(_PRIORITY_CHECK, name="priority_level_valid"),
    )
    op.create_index(
        "ix_visual_incident_clusters_district_code", "visual_incident_clusters", ["district_code"]
    )
    op.create_index(
        "ix_visual_incident_clusters_created_at", "visual_incident_clusters", ["created_at"]
    )

    op.create_table(
        "visual_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, nullable=False),
        sa.Column(
            "cluster_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("visual_incident_clusters.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "district_code",
            sa.String(length=32),
            sa.ForeignKey("districts.code", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "settlement_code",
            sa.String(length=40),
            sa.ForeignKey("settlements.code", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "reporter_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column(
            "geom", geoalchemy2.Geometry(geometry_type="POINT", srid=4326), nullable=False
        ),
        sa.Column("gps_accuracy_m", sa.Float(), nullable=True),
        sa.Column("gps_permission_granted", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("citizen_description", sa.Text(), nullable=True),
        sa.Column("citizen_category", sa.String(length=48), nullable=True),
        sa.Column("image_storage_key", sa.String(length=255), nullable=False),
        sa.Column("image_sha256", sa.String(length=64), nullable=False),
        sa.Column("image_dhash", sa.String(length=16), nullable=False),
        sa.Column("image_mime_type", sa.String(length=32), nullable=False),
        sa.Column("image_size_bytes", sa.Integer(), nullable=False),
        sa.Column("image_width", sa.Integer(), nullable=False),
        sa.Column("image_height", sa.Integer(), nullable=False),
        sa.Column("retention_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ai_inference_status", sa.String(length=24), nullable=False),
        sa.Column("ai_predicted_category", sa.String(length=48), nullable=False),
        sa.Column("ai_confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column(
            "ai_secondary_categories",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column(
            "ai_visual_evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="[]",
        ),
        sa.Column("ai_model_name", sa.String(length=120), nullable=False),
        sa.Column("ai_model_version", sa.String(length=64), nullable=False),
        sa.Column("ai_inferred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ai_abstained", sa.Boolean(), nullable=False, server_default="true"),
        sa.Column("ai_uncertainty_reason", sa.String(length=400), nullable=True),
        sa.Column("is_probable_duplicate", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("duplicate_reason", sa.String(length=240), nullable=True),
        sa.Column(
            "duplicate_of_report_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("visual_reports.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "geospatial_assessment",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("criticality_score", sa.Float(), nullable=False, server_default="0"),
        sa.Column("priority_level", sa.String(length=8), nullable=False, server_default="P3"),
        sa.Column("criticality_confidence", sa.Float(), nullable=False, server_default="0"),
        sa.Column(
            "criticality_insufficient_data", sa.Boolean(), nullable=False, server_default="true"
        ),
        sa.Column(
            "criticality_breakdown",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default="{}",
        ),
        sa.Column("verification_status", sa.String(length=32), nullable=False),
        sa.Column("verified_category", sa.String(length=48), nullable=True),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column(
            "verified_by_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_notes", sa.String(length=500), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "reporter_user_id", "idempotency_key", name="uq_visual_report_idempotency"
        ),
        sa.CheckConstraint(f"ai_predicted_category IN {_CATEGORIES}", name="ai_cat_valid"),
        sa.CheckConstraint(
            f"citizen_category IS NULL OR citizen_category IN {_CATEGORIES}",
            name="citizen_cat_valid",
        ),
        sa.CheckConstraint(
            f"verified_category IS NULL OR verified_category IN {_CATEGORIES}",
            name="verified_cat_valid",
        ),
        sa.CheckConstraint(_INFERENCE_CHECK, name="inference_status_valid"),
        sa.CheckConstraint(_VERIFICATION_CHECK, name="verification_status_valid"),
        sa.CheckConstraint(_PROVENANCE_CHECK, name="provenance_valid"),
        sa.CheckConstraint(_PRIORITY_CHECK, name="priority_level_valid"),
    )
    op.create_index("ix_visual_reports_cluster_id", "visual_reports", ["cluster_id"])
    op.create_index("ix_visual_reports_district_code", "visual_reports", ["district_code"])
    op.create_index("ix_visual_reports_settlement_code", "visual_reports", ["settlement_code"])
    op.create_index("ix_visual_reports_reporter_user_id", "visual_reports", ["reporter_user_id"])
    op.create_index("ix_visual_reports_image_sha256", "visual_reports", ["image_sha256"])
    op.create_index("ix_visual_reports_image_dhash", "visual_reports", ["image_dhash"])
    op.create_index("ix_visual_reports_created_at", "visual_reports", ["created_at"])


def downgrade() -> None:
    op.drop_table("visual_reports")
    op.drop_table("visual_incident_clusters")
