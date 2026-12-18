"""PostgreSQL ORM models for settlement demographics, inventories, and stock ledger."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from frostline.db.base import Base
from frostline.db.models import PROVENANCE_VALUES_SQL

CATEGORY_VALUES_SQL = (
    "category IN ('food', 'drinking_water', 'heating_fuel', 'essential_medicine')"
)


class ResourceCategory(StrEnum):
    FOOD = "food"
    DRINKING_WATER = "drinking_water"
    HEATING_FUEL = "heating_fuel"
    ESSENTIAL_MEDICINE = "essential_medicine"


CATEGORY_CANONICAL_UNITS: dict[ResourceCategory, str] = {
    ResourceCategory.FOOD: "kg",
    ResourceCategory.DRINKING_WATER: "liters",
    ResourceCategory.HEATING_FUEL: "kwh_equiv",
    ResourceCategory.ESSENTIAL_MEDICINE: "patient_days",
}


class SettlementDemographics(Base):
    """Explicitly recorded population and vulnerability counts per settlement.

    Never auto-seeded with invented numbers; must carry provenance and source.
    """

    __tablename__ = "settlement_demographics"
    __table_args__ = (
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint("total_population > 0", name="total_population_positive"),
        CheckConstraint("households > 0", name="households_positive"),
    )

    settlement_code: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("settlements.code", ondelete="CASCADE"),
        primary_key=True,
    )
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    total_population: Mapped[int] = mapped_column(Integer, nullable=False)
    households: Mapped[int] = mapped_column(Integer, nullable=False)
    elderly_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    children_under_5_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    persons_with_disabilities_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    pregnant_or_lactating_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chronic_medical_dependent_count: Mapped[int] = mapped_column(
        Integer, nullable=False, default=0
    )
    provenance: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )

    @property
    def vulnerable_total(self) -> int:
        raw_sum = (
            self.elderly_count
            + self.children_under_5_count
            + self.persons_with_disabilities_count
            + self.pregnant_or_lactating_count
            + self.chronic_medical_dependent_count
        )
        return min(raw_sum, self.total_population)


class SettlementInventory(Base):
    __tablename__ = "settlement_inventories"
    __table_args__ = (
        UniqueConstraint("settlement_code", "category", name="uq_settlement_inventory_cat"),
        CheckConstraint(CATEGORY_VALUES_SQL, name="category_valid"),
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint("quantity >= 0", name="quantity_non_negative"),
    )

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
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    provenance: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class DepotInventory(Base):
    __tablename__ = "depot_inventories"
    __table_args__ = (
        UniqueConstraint("depot_code", "category", name="uq_depot_inventory_cat"),
        CheckConstraint(CATEGORY_VALUES_SQL, name="category_valid"),
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint("quantity >= 0", name="quantity_non_negative"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    depot_code: Mapped[str] = mapped_column(
        String(40),
        ForeignKey("supply_depots.code", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    quantity: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    provenance: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    recorded_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class InventoryTransaction(Base):
    """Immutable log of settlement and depot stockpile updates."""

    __tablename__ = "inventory_transactions"
    __table_args__ = (
        CheckConstraint(CATEGORY_VALUES_SQL, name="category_valid"),
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint("target_type IN ('settlement', 'depot')", name="target_type_valid"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    target_type: Mapped[str] = mapped_column(String(20), nullable=False)
    target_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    previous_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    resulting_quantity: Mapped[float] = mapped_column(Float, nullable=False)
    unit: Mapped[str] = mapped_column(String(32), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    provenance: Mapped[str] = mapped_column(String(20), nullable=False)
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC), index=True
    )
