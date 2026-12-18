"""PostGIS ORM models for settlements, mountain passes, supply depots, and road segments."""

from __future__ import annotations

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
)
from sqlalchemy.orm import Mapped, mapped_column

from frostline.db.base import Base
from frostline.db.models import PROVENANCE_VALUES_SQL

OPERATIONAL_STATUS_SQL = "operational_status IN ('unknown', 'open', 'restricted', 'closed')"
STATUS_PROVENANCE_SQL = (
    "status_provenance IS NULL OR "
    "status_provenance IN ('live', 'verified', 'estimated', 'synthetic')"
)


class OperationalStatus(StrEnum):
    UNKNOWN = "unknown"
    OPEN = "open"
    RESTRICTED = "restricted"
    CLOSED = "closed"


class Settlement(Base):
    __tablename__ = "settlements"
    __table_args__ = (CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),)

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    valley: Mapped[str] = mapped_column(String(80), nullable=False)
    settlement_type: Mapped[str] = mapped_column(String(40), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    elevation_m: Mapped[int] = mapped_column(Integer, nullable=False)
    population_census_2011: Mapped[int | None] = mapped_column(Integer, nullable=True)
    geom: Mapped[Any] = mapped_column(Geometry(geometry_type="POINT", srid=4326), nullable=False)
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="verified")
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class MountainPass(Base):
    __tablename__ = "mountain_passes"
    __table_args__ = (
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint(OPERATIONAL_STATUS_SQL, name="operational_status_valid"),
        CheckConstraint(STATUS_PROVENANCE_SQL, name="status_provenance_valid"),
    )

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(140), nullable=False)
    highway_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    is_tunnel: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    elevation_m: Mapped[int] = mapped_column(Integer, nullable=False)
    geom: Mapped[Any] = mapped_column(Geometry(geometry_type="POINT", srid=4326), nullable=False)
    operational_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=OperationalStatus.UNKNOWN.value
    )
    status_provenance: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="verified")
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class SupplyDepot(Base):
    __tablename__ = "supply_depots"
    __table_args__ = (CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),)

    code: Mapped[str] = mapped_column(String(40), primary_key=True)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    settlement_code: Mapped[str] = mapped_column(
        String(40), ForeignKey("settlements.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    depot_tier: Mapped[str] = mapped_column(String(40), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    elevation_m: Mapped[int] = mapped_column(Integer, nullable=False)
    geom: Mapped[Any] = mapped_column(Geometry(geometry_type="POINT", srid=4326), nullable=False)
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="verified")
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )


class RoadSegment(Base):
    __tablename__ = "road_segments"
    __table_args__ = (
        CheckConstraint(PROVENANCE_VALUES_SQL, name="provenance_valid"),
        CheckConstraint(OPERATIONAL_STATUS_SQL, name="operational_status_valid"),
        CheckConstraint(STATUS_PROVENANCE_SQL, name="status_provenance_valid"),
    )

    code: Mapped[str] = mapped_column(String(48), primary_key=True)
    district_code: Mapped[str] = mapped_column(
        String(32), ForeignKey("districts.code", ondelete="RESTRICT"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(160), nullable=False)
    highway_ref: Mapped[str] = mapped_column(String(64), nullable=False)
    from_node_type: Mapped[str] = mapped_column(String(24), nullable=False)
    from_node_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    to_node_type: Mapped[str] = mapped_column(String(24), nullable=False)
    to_node_code: Mapped[str] = mapped_column(String(40), nullable=False, index=True)
    pass_code: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("mountain_passes.code", ondelete="SET NULL"), nullable=True
    )
    length_km: Mapped[float] = mapped_column(Float, nullable=False)
    max_elevation_m: Mapped[int] = mapped_column(Integer, nullable=False)
    geom: Mapped[Any] = mapped_column(
        Geometry(geometry_type="LINESTRING", srid=4326), nullable=False
    )
    operational_status: Mapped[str] = mapped_column(
        String(20), nullable=False, default=OperationalStatus.UNKNOWN.value
    )
    status_provenance: Mapped[str | None] = mapped_column(String(20), nullable=True)
    status_source: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    provenance: Mapped[str] = mapped_column(String(20), nullable=False, default="verified")
    source: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=lambda: datetime.now(UTC)
    )
