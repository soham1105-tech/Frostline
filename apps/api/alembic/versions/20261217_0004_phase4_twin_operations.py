"""Phase 4: Winter Digital Twin simulation runs and Operational Command alerts/actions.

Revision ID: 20261217_0004
Revises: 20261217_0003
Create Date: 2026-12-17 10:05:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261217_0004"
down_revision: str | Sequence[str] | None = "20261217_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROVENANCE_CHECK = "provenance IN ('live', 'verified', 'estimated', 'synthetic')"


def upgrade() -> None:
    op.create_table(
        "simulation_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("description", sa.String(length=500), nullable=True),
        sa.Column("scenario_hash", sa.String(length=64), nullable=False),
        sa.Column("parameters", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("baseline_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("scenario_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("diff_summary", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("settlement_results", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("provenance", sa.String(length=20), server_default="synthetic", nullable=False),
        sa.Column("is_simulated", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint("provenance = 'synthetic'", name=op.f("ck_simulation_runs_synthetic_only")),
        sa.CheckConstraint("is_simulated = true", name=op.f("ck_simulation_runs_is_simulated_true")),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_simulation_runs_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_simulation_runs_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_simulation_runs")),
    )
    op.create_index(
        op.f("ix_simulation_runs_district_code"), "simulation_runs", ["district_code"], unique=False
    )
    op.create_index(
        op.f("ix_simulation_runs_scenario_hash"), "simulation_runs", ["scenario_hash"], unique=False
    )
    op.create_index(
        op.f("ix_simulation_runs_created_at"), "simulation_runs", ["created_at"], unique=False
    )

    op.create_table(
        "operational_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("settlement_code", sa.String(length=40), nullable=False),
        sa.Column("alert_type", sa.String(length=40), nullable=False),
        sa.Column("severity", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), server_default="active", nullable=False),
        sa.Column("dedupe_key", sa.String(length=160), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("explanation", sa.String(length=1000), nullable=False),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("provenance", sa.String(length=20), server_default="estimated", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column(
            "last_evaluated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "provenance IN ('live', 'verified', 'estimated')",
            name=op.f("ck_operational_alerts_non_synthetic_only"),
        ),
        sa.CheckConstraint(
            "severity IN ('critical', 'high', 'moderate')",
            name=op.f("ck_operational_alerts_severity_valid"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'acknowledged', 'resolved')",
            name=op.f("ck_operational_alerts_status_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_operational_alerts_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_code"],
            ["settlements.code"],
            name=op.f("fk_operational_alerts_settlement_code_settlements"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operational_alerts")),
    )
    op.create_index(
        op.f("ix_operational_alerts_district_code"),
        "operational_alerts",
        ["district_code"],
        unique=False,
    )
    op.create_index(
        "uq_active_alert_dedupe",
        "operational_alerts",
        ["dedupe_key"],
        unique=True,
        postgresql_where=sa.text("status != 'resolved'"),
    )

    op.create_table(
        "operational_actions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("settlement_code", sa.String(length=40), nullable=False),
        sa.Column("alert_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("action_type", sa.String(length=48), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("description", sa.String(length=1000), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="open", nullable=False),
        sa.Column("version", sa.Integer(), server_default="1", nullable=False),
        sa.Column("assigned_to_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("dispatch_approved_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("closure_approved_by_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("provenance", sa.String(length=20), server_default="verified", nullable=False),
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
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('open', 'acknowledged', 'dispatched', 'verified', 'closed')",
            name=op.f("ck_operational_actions_status_valid"),
        ),
        sa.CheckConstraint(
            _PROVENANCE_CHECK, name=op.f("ck_operational_actions_provenance_valid")
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_operational_actions_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_code"],
            ["settlements.code"],
            name=op.f("fk_operational_actions_settlement_code_settlements"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["alert_id"],
            ["operational_alerts.id"],
            name=op.f("fk_operational_actions_alert_id_operational_alerts"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["assigned_to_user_id"],
            ["users.id"],
            name=op.f("fk_operational_actions_assigned_to_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            name=op.f("fk_operational_actions_created_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["dispatch_approved_by_user_id"],
            ["users.id"],
            name=op.f("fk_operational_actions_dispatch_approved_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.ForeignKeyConstraint(
            ["closure_approved_by_user_id"],
            ["users.id"],
            name=op.f("fk_operational_actions_closure_approved_by_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_operational_actions")),
    )
    op.create_index(
        op.f("ix_operational_actions_district_code"),
        "operational_actions",
        ["district_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_operational_actions_status"), "operational_actions", ["status"], unique=False
    )

    op.create_table(
        "action_status_history",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("from_status", sa.String(length=24), nullable=True),
        sa.Column("to_status", sa.String(length=24), nullable=False),
        sa.Column("actor_user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_role", sa.String(length=32), nullable=False),
        sa.Column("notes", sa.String(length=1000), nullable=True),
        sa.Column(
            "evidence",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "human_approval_confirmed",
            sa.Boolean(),
            server_default=sa.text("false"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["action_id"],
            ["operational_actions.id"],
            name=op.f("fk_action_status_history_action_id_operational_actions"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            name=op.f("fk_action_status_history_actor_user_id_users"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_action_status_history")),
    )
    op.create_index(
        op.f("ix_action_status_history_action_id"),
        "action_status_history",
        ["action_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_table("action_status_history")
    op.drop_table("operational_actions")
    op.drop_table("operational_alerts")
    op.drop_table("simulation_runs")
