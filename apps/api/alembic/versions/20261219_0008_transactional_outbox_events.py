"""Stage 1: Transactional outbox (domain_outbox_events) and idempotent consumer ledger (processed_events).

Revision ID: 20261219_0008
Revises: 20261217_0007
Create Date: 2026-12-19 20:00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261219_0008"
down_revision: str | Sequence[str] | None = "20261217_0007"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROVENANCE_CHECK = "provenance IN ('live', 'verified', 'estimated', 'synthetic')"
_STATUS_CHECK = "status IN ('pending', 'published', 'failed', 'dead_letter')"
_SEVERITY_CHECK = "severity IN ('info', 'warning', 'high', 'critical')"
_CONSUMER_STATUS_CHECK = "status IN ('processed', 'failed')"


def upgrade() -> None:
    op.create_table(
        "domain_outbox_events",
        sa.Column("sequence_no", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("schema_version", sa.String(length=16), nullable=False, server_default="1.0"),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column(
            "district_code",
            sa.String(length=32),
            sa.ForeignKey("districts.code", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("aggregate_type", sa.String(length=64), nullable=False),
        sa.Column("aggregate_id", sa.String(length=128), nullable=False),
        sa.Column("severity", sa.String(length=16), nullable=False, server_default="info"),
        sa.Column("provenance", sa.String(length=24), nullable=False),
        sa.Column("correlation_id", sa.String(length=64), nullable=False),
        sa.Column("causation_id", sa.String(length=64), nullable=True),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="pending"),
        sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("max_attempts", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("next_attempt_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("event_id", name="uq_domain_outbox_event_id"),
        sa.CheckConstraint(_PROVENANCE_CHECK, name="ck_domain_outbox_provenance"),
        sa.CheckConstraint(_STATUS_CHECK, name="ck_domain_outbox_status"),
        sa.CheckConstraint(_SEVERITY_CHECK, name="ck_domain_outbox_severity"),
        sa.CheckConstraint("attempt_count >= 0", name="ck_domain_outbox_attempt_count"),
        sa.CheckConstraint("max_attempts >= 1", name="ck_domain_outbox_max_attempts"),
    )
    op.create_index(
        "ix_domain_outbox_district_seq",
        "domain_outbox_events",
        ["district_code", "sequence_no"],
    )
    op.create_index(
        "ix_domain_outbox_status_next_attempt",
        "domain_outbox_events",
        ["status", "next_attempt_at"],
    )
    op.create_index(
        "ix_domain_outbox_correlation",
        "domain_outbox_events",
        ["correlation_id"],
    )
    op.create_index(
        "ix_domain_outbox_type_created",
        "domain_outbox_events",
        ["event_type", "created_at"],
    )

    op.create_table(
        "processed_events",
        sa.Column("id", sa.BigInteger(), autoincrement=True, primary_key=True),
        sa.Column("consumer_name", sa.String(length=80), nullable=False),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=24), nullable=False, server_default="processed"),
        sa.Column(
            "result_summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "consumer_name",
            "event_id",
            name="uq_processed_events_consumer_event",
        ),
        sa.CheckConstraint(_CONSUMER_STATUS_CHECK, name="ck_processed_events_status"),
    )
    op.create_index(
        "ix_processed_events_event_id",
        "processed_events",
        ["event_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_processed_events_event_id", table_name="processed_events")
    op.drop_table("processed_events")
    op.drop_index("ix_domain_outbox_type_created", table_name="domain_outbox_events")
    op.drop_index("ix_domain_outbox_correlation", table_name="domain_outbox_events")
    op.drop_index("ix_domain_outbox_status_next_attempt", table_name="domain_outbox_events")
    op.drop_index("ix_domain_outbox_district_seq", table_name="domain_outbox_events")
    op.drop_table("domain_outbox_events")
