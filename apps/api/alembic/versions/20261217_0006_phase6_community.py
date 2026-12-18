"""Phase 6: Citizen Community Network reports and peer validations.

Revision ID: 20261217_0006
Revises: 20261217_0005
Create Date: 2026-12-17 10:40:00
"""

from __future__ import annotations

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261217_0006"
down_revision: str | Sequence[str] | None = "20261217_0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROVENANCE_CHECK = "provenance IN ('live', 'verified', 'estimated', 'synthetic')"
_CATEGORY_CHECK = (
    "category IN ('blocked_road', 'snowfall_hazard', 'infrastructure_damage', "
    "'food_shortage', 'water_shortage', 'fuel_shortage', 'medicine_shortage', "
    "'emergency_assistance')"
)
_SEVERITY_CHECK = "severity IN ('low', 'medium', 'high', 'critical')"
_VERIF_CHECK = (
    "verification_status IN ('unverified', 'community_corroborated', "
    "'responder_verified', 'rejected')"
)


def upgrade() -> None:
    op.create_table(
        "community_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("settlement_code", sa.String(length=40), nullable=True),
        sa.Column("reporter_user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False),
        sa.Column("category", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry(
                geometry_type="POINT", srid=4326, from_text="ST_GeomFromEWKT", name="geometry"
            ),
            nullable=False,
        ),
        sa.Column(
            "verification_status",
            sa.String(length=32),
            server_default="unverified",
            nullable=False,
        ),
        sa.Column("provenance", sa.String(length=20), server_default="estimated", nullable=False),
        sa.Column("confirm_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("deny_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("possible_duplicate_of_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("verified_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("verification_notes", sa.String(length=500), nullable=True),
        sa.Column("client_created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(_CATEGORY_CHECK, name=op.f("ck_community_reports_category_valid")),
        sa.CheckConstraint(_SEVERITY_CHECK, name=op.f("ck_community_reports_severity_valid")),
        sa.CheckConstraint(
            _VERIF_CHECK, name=op.f("ck_community_reports_verification_status_valid")
        ),
        sa.CheckConstraint(_PROVENANCE_CHECK, name=op.f("ck_community_reports_provenance_valid")),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_community_reports_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_code"],
            ["settlements.code"],
            name=op.f("fk_community_reports_settlement_code_settlements"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["reporter_user_id"],
            ["users.id"],
            name=op.f("fk_community_reports_reporter_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["possible_duplicate_of_id"],
            ["community_reports.id"],
            name=op.f("fk_community_reports_possible_duplicate_of_id_community_reports"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["verified_by_user_id"],
            ["users.id"],
            name=op.f("fk_community_reports_verified_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_community_reports")),
        sa.UniqueConstraint(
            "reporter_user_id", "idempotency_key", name="uq_community_report_idempotency"
        ),
    )
    op.create_index(
        op.f("ix_community_reports_district_code"),
        "community_reports",
        ["district_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_community_reports_settlement_code"),
        "community_reports",
        ["settlement_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_community_reports_reporter_user_id"),
        "community_reports",
        ["reporter_user_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_community_reports_category"), "community_reports", ["category"], unique=False
    )
    op.create_index(
        op.f("ix_community_reports_created_at"), "community_reports", ["created_at"], unique=False
    )

    op.create_table(
        "report_validations",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("report_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("vote", sa.String(length=16), nullable=False),
        sa.Column("note", sa.String(length=300), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint("vote IN ('confirm', 'deny')", name=op.f("ck_report_validations_vote_valid")),
        sa.ForeignKeyConstraint(
            ["report_id"],
            ["community_reports.id"],
            name=op.f("fk_report_validations_report_id_community_reports"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_report_validations_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_report_validations")),
        sa.UniqueConstraint("report_id", "user_id", name="uq_report_validation_user"),
    )
    op.create_index(
        op.f("ix_report_validations_report_id"), "report_validations", ["report_id"], unique=False
    )


def downgrade() -> None:
    op.drop_table("report_validations")
    op.drop_table("community_reports")
