"""SQLAlchemy models for transactional outbox and idempotent consumer tracking."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from frostline.db.base import Base


class OutboxStatus(StrEnum):
    PENDING = "pending"
    PUBLISHED = "published"
    FAILED = "failed"
    DEAD_LETTER = "dead_letter"


class EventSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    HIGH = "high"
    CRITICAL = "critical"


class DomainOutboxEvent(Base):
    """Transactional outbox row written atomically alongside operational state changes."""

    __tablename__ = "domain_outbox_events"
    __table_args__ = (
        UniqueConstraint("event_id", name="uq_domain_outbox_event_id"),
        CheckConstraint(
            "provenance IN ('live', 'verified', 'estimated', 'synthetic')",
            name="ck_domain_outbox_provenance",
        ),
        CheckConstraint(
            "status IN ('pending', 'published', 'failed', 'dead_letter')",
            name="ck_domain_outbox_status",
        ),
        CheckConstraint(
            "severity IN ('info', 'warning', 'high', 'critical')",
            name="ck_domain_outbox_severity",
        ),
        CheckConstraint("attempt_count >= 0", name="ck_domain_outbox_attempt_count"),
        CheckConstraint("max_attempts >= 1", name="ck_domain_outbox_max_attempts"),
        Index("ix_domain_outbox_district_seq", "district_code", "sequence_no"),
        Index("ix_domain_outbox_status_next_attempt", "status", "next_attempt_at"),
        Index("ix_domain_outbox_correlation", "correlation_id"),
        Index("ix_domain_outbox_type_created", "event_type", "created_at"),
    )

    sequence_no: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), nullable=False, default=uuid.uuid4
    )
    schema_version: Mapped[str] = mapped_column(String(16), nullable=False, default="1.0")
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False
    )
    aggregate_type: Mapped[str] = mapped_column(String(64), nullable=False)
    aggregate_id: Mapped[str] = mapped_column(String(128), nullable=False)
    severity: Mapped[str] = mapped_column(
        String(16), nullable=False, default=EventSeverity.INFO.value
    )
    provenance: Mapped[str] = mapped_column(String(24), nullable=False)
    correlation_id: Mapped[str] = mapped_column(String(64), nullable=False)
    causation_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=OutboxStatus.PENDING.value
    )
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=5)
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class ProcessedEvent(Base):
    """Idempotency ledger preventing duplicate side-effects under at-least-once delivery."""

    __tablename__ = "processed_events"
    __table_args__ = (
        UniqueConstraint("consumer_name", "event_id", name="uq_processed_events_consumer_event"),
        CheckConstraint("status IN ('processed', 'failed')", name="ck_processed_events_status"),
        Index("ix_processed_events_event_id", "event_id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    consumer_name: Mapped[str] = mapped_column(String(80), nullable=False)
    event_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    district_code: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="processed")
    result_summary: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    processed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
