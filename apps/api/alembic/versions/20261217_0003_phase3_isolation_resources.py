"""Phase 3: Demographics, survival inventories, stock ledger, and isolation assessments.

Revision ID: 20261217_0003
Revises: 20261217_0002
Create Date: 2026-12-17 09:50:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261217_0003"
down_revision: str | Sequence[str] | None = "20261217_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROVENANCE_CHECK = "provenance IN ('live', 'verified', 'estimated', 'synthetic')"
_CATEGORY_CHECK = "category IN ('food', 'drinking_water', 'heating_fuel', 'essential_medicine')"


def upgrade() -> None:
    op.create_table(
        "settlement_demographics",
        sa.Column("settlement_code", sa.String(length=40), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("total_population", sa.Integer(), nullable=False),
        sa.Column("households", sa.Integer(), nullable=False),
        sa.Column("elderly_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("children_under_5_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "persons_with_disabilities_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "pregnant_or_lactating_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column(
            "chronic_medical_dependent_count", sa.Integer(), server_default="0", nullable=False
        ),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column("updated_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            _PROVENANCE_CHECK, name=op.f("ck_settlement_demographics_provenance_valid")
        ),
        sa.CheckConstraint(
            "total_population > 0",
            name=op.f("ck_settlement_demographics_total_population_positive"),
        ),
        sa.CheckConstraint(
            "households > 0", name=op.f("ck_settlement_demographics_households_positive")
        ),
        sa.ForeignKeyConstraint(
            ["settlement_code"],
            ["settlements.code"],
            name=op.f("fk_settlement_demographics_settlement_code_settlements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_settlement_demographics_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name=op.f("fk_settlement_demographics_updated_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("settlement_code", name=op.f("pk_settlement_demographics")),
    )
    op.create_index(
        op.f("ix_settlement_demographics_district_code"),
        "settlement_demographics",
        ["district_code"],
        unique=False,
    )

    op.create_table(
        "settlement_inventories",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("settlement_code", sa.String(length=40), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column("updated_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            _CATEGORY_CHECK, name=op.f("ck_settlement_inventories_category_valid")
        ),
        sa.CheckConstraint(
            _PROVENANCE_CHECK, name=op.f("ck_settlement_inventories_provenance_valid")
        ),
        sa.CheckConstraint(
            "quantity >= 0", name=op.f("ck_settlement_inventories_quantity_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_settlement_inventories_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_code"],
            ["settlements.code"],
            name=op.f("fk_settlement_inventories_settlement_code_settlements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name=op.f("fk_settlement_inventories_updated_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_settlement_inventories")),
        sa.UniqueConstraint("settlement_code", "category", name="uq_settlement_inventory_cat"),
    )
    op.create_index(
        op.f("ix_settlement_inventories_district_code"),
        "settlement_inventories",
        ["district_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_settlement_inventories_settlement_code"),
        "settlement_inventories",
        ["settlement_code"],
        unique=False,
    )

    op.create_table(
        "depot_inventories",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("depot_code", sa.String(length=40), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("quantity", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column("updated_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(_CATEGORY_CHECK, name=op.f("ck_depot_inventories_category_valid")),
        sa.CheckConstraint(
            _PROVENANCE_CHECK, name=op.f("ck_depot_inventories_provenance_valid")
        ),
        sa.CheckConstraint(
            "quantity >= 0", name=op.f("ck_depot_inventories_quantity_non_negative")
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_depot_inventories_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["depot_code"],
            ["supply_depots.code"],
            name=op.f("fk_depot_inventories_depot_code_supply_depots"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["updated_by_user_id"],
            ["users.id"],
            name=op.f("fk_depot_inventories_updated_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_depot_inventories")),
        sa.UniqueConstraint("depot_code", "category", name="uq_depot_inventory_cat"),
    )
    op.create_index(
        op.f("ix_depot_inventories_district_code"),
        "depot_inventories",
        ["district_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_depot_inventories_depot_code"),
        "depot_inventories",
        ["depot_code"],
        unique=False,
    )

    op.create_table(
        "inventory_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("target_type", sa.String(length=20), nullable=False),
        sa.Column("target_code", sa.String(length=40), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("previous_quantity", sa.Float(), nullable=True),
        sa.Column("resulting_quantity", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(length=32), nullable=False),
        sa.Column("reason", sa.String(length=255), nullable=True),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            _CATEGORY_CHECK, name=op.f("ck_inventory_transactions_category_valid")
        ),
        sa.CheckConstraint(
            _PROVENANCE_CHECK, name=op.f("ck_inventory_transactions_provenance_valid")
        ),
        sa.CheckConstraint(
            "target_type IN ('settlement', 'depot')",
            name=op.f("ck_inventory_transactions_target_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_inventory_transactions_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_inventory_transactions_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_inventory_transactions")),
    )
    op.create_index(
        op.f("ix_inventory_transactions_district_code"),
        "inventory_transactions",
        ["district_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_inventory_transactions_target_code"),
        "inventory_transactions",
        ["target_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_inventory_transactions_created_at"),
        "inventory_transactions",
        ["created_at"],
        unique=False,
    )

    op.create_table(
        "isolation_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("settlement_code", sa.String(length=40), nullable=False),
        sa.Column("risk_score", sa.Float(), nullable=False),
        sa.Column("risk_band", sa.String(length=20), nullable=False),
        sa.Column("isolation_likelihood", sa.String(length=20), nullable=False),
        sa.Column("confidence", sa.Float(), nullable=False),
        sa.Column("factor_contributions", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "critical_road_dependencies", postgresql.JSONB(astext_type=sa.Text()), nullable=False
        ),
        sa.Column("data_limitations", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("evaluated_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "evaluated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            _PROVENANCE_CHECK, name=op.f("ck_isolation_assessments_provenance_valid")
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_isolation_assessments_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_code"],
            ["settlements.code"],
            name=op.f("fk_isolation_assessments_settlement_code_settlements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["evaluated_by_user_id"],
            ["users.id"],
            name=op.f("fk_isolation_assessments_evaluated_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_isolation_assessments")),
    )
    op.create_index(
        op.f("ix_isolation_assessments_district_code"),
        "isolation_assessments",
        ["district_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_isolation_assessments_settlement_code"),
        "isolation_assessments",
        ["settlement_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_isolation_assessments_evaluated_at"),
        "isolation_assessments",
        ["evaluated_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("isolation_assessments")
    op.drop_table("inventory_transactions")
    op.drop_table("depot_inventories")
    op.drop_table("settlement_inventories")
    op.drop_table("settlement_demographics")
