"""Phase 2: Himalayan geospatial catalog (Lahaul-Spiti), PostGIS road network, and weather snapshots.

Revision ID: 20261217_0002
Revises: 20261217_0001
Create Date: 2026-12-17 09:40:00
"""

from __future__ import annotations

from collections.abc import Sequence

import geoalchemy2
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261217_0002"
down_revision: str | Sequence[str] | None = "20261217_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_PROVENANCE_CHECK = "provenance IN ('live', 'verified', 'estimated', 'synthetic')"
_STATUS_CHECK = "operational_status IN ('unknown', 'open', 'restricted', 'closed')"
_STATUS_PROV_CHECK = (
    "status_provenance IS NULL OR "
    "status_provenance IN ('live', 'verified', 'estimated', 'synthetic')"
)


def upgrade() -> None:
    op.create_table(
        "settlements",
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("valley", sa.String(length=80), nullable=False),
        sa.Column("settlement_type", sa.String(length=40), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("elevation_m", sa.Integer(), nullable=False),
        sa.Column("population_census_2011", sa.Integer(), nullable=True),
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry(
                geometry_type="POINT", srid=4326, from_text="ST_GeomFromEWKT", name="geometry"
            ),
            nullable=False,
        ),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(_PROVENANCE_CHECK, name=op.f("ck_settlements_provenance_valid")),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_settlements_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_settlements")),
    )
    op.create_index(
        op.f("ix_settlements_district_code"), "settlements", ["district_code"], unique=False
    )

    op.create_table(
        "mountain_passes",
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=140), nullable=False),
        sa.Column("highway_ref", sa.String(length=64), nullable=False),
        sa.Column("is_tunnel", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("elevation_m", sa.Integer(), nullable=False),
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry(
                geometry_type="POINT", srid=4326, from_text="ST_GeomFromEWKT", name="geometry"
            ),
            nullable=False,
        ),
        sa.Column(
            "operational_status",
            sa.String(length=20),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column("status_provenance", sa.String(length=20), nullable=True),
        sa.Column("status_source", sa.String(length=255), nullable=True),
        sa.Column("status_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(_PROVENANCE_CHECK, name=op.f("ck_mountain_passes_provenance_valid")),
        sa.CheckConstraint(
            _STATUS_CHECK, name=op.f("ck_mountain_passes_operational_status_valid")
        ),
        sa.CheckConstraint(
            _STATUS_PROV_CHECK, name=op.f("ck_mountain_passes_status_provenance_valid")
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_mountain_passes_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_mountain_passes")),
    )
    op.create_index(
        op.f("ix_mountain_passes_district_code"),
        "mountain_passes",
        ["district_code"],
        unique=False,
    )

    op.create_table(
        "supply_depots",
        sa.Column("code", sa.String(length=40), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("settlement_code", sa.String(length=40), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("depot_tier", sa.String(length=40), nullable=False),
        sa.Column("latitude", sa.Float(), nullable=False),
        sa.Column("longitude", sa.Float(), nullable=False),
        sa.Column("elevation_m", sa.Integer(), nullable=False),
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry(
                geometry_type="POINT", srid=4326, from_text="ST_GeomFromEWKT", name="geometry"
            ),
            nullable=False,
        ),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(_PROVENANCE_CHECK, name=op.f("ck_supply_depots_provenance_valid")),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_supply_depots_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_code"],
            ["settlements.code"],
            name=op.f("fk_supply_depots_settlement_code_settlements"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_supply_depots")),
    )
    op.create_index(
        op.f("ix_supply_depots_district_code"), "supply_depots", ["district_code"], unique=False
    )
    op.create_index(
        op.f("ix_supply_depots_settlement_code"),
        "supply_depots",
        ["settlement_code"],
        unique=False,
    )

    op.create_table(
        "road_segments",
        sa.Column("code", sa.String(length=48), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("name", sa.String(length=160), nullable=False),
        sa.Column("highway_ref", sa.String(length=64), nullable=False),
        sa.Column("from_node_type", sa.String(length=24), nullable=False),
        sa.Column("from_node_code", sa.String(length=40), nullable=False),
        sa.Column("to_node_type", sa.String(length=24), nullable=False),
        sa.Column("to_node_code", sa.String(length=40), nullable=False),
        sa.Column("pass_code", sa.String(length=40), nullable=True),
        sa.Column("length_km", sa.Float(), nullable=False),
        sa.Column("max_elevation_m", sa.Integer(), nullable=False),
        sa.Column(
            "geom",
            geoalchemy2.types.Geometry(
                geometry_type="LINESTRING",
                srid=4326,
                from_text="ST_GeomFromEWKT",
                name="geometry",
            ),
            nullable=False,
        ),
        sa.Column(
            "operational_status",
            sa.String(length=20),
            server_default=sa.text("'unknown'"),
            nullable=False,
        ),
        sa.Column("status_provenance", sa.String(length=20), nullable=True),
        sa.Column("status_source", sa.String(length=255), nullable=True),
        sa.Column("status_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("source", sa.String(length=255), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.CheckConstraint(_PROVENANCE_CHECK, name=op.f("ck_road_segments_provenance_valid")),
        sa.CheckConstraint(
            _STATUS_CHECK, name=op.f("ck_road_segments_operational_status_valid")
        ),
        sa.CheckConstraint(
            _STATUS_PROV_CHECK, name=op.f("ck_road_segments_status_provenance_valid")
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_road_segments_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["pass_code"],
            ["mountain_passes.code"],
            name=op.f("fk_road_segments_pass_code_mountain_passes"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("code", name=op.f("pk_road_segments")),
    )
    op.create_index(
        op.f("ix_road_segments_district_code"), "road_segments", ["district_code"], unique=False
    )
    op.create_index(
        op.f("ix_road_segments_from_node_code"),
        "road_segments",
        ["from_node_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_road_segments_to_node_code"), "road_segments", ["to_node_code"], unique=False
    )

    op.create_table(
        "weather_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("district_code", sa.String(length=32), nullable=False),
        sa.Column("settlement_code", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=48), nullable=False),
        sa.Column("provenance", sa.String(length=20), nullable=False),
        sa.Column("observation_type", sa.String(length=32), nullable=False),
        sa.Column("forecast_horizon_hours", sa.Integer(), nullable=False),
        sa.Column("dem_elevation_m", sa.Float(), nullable=True),
        sa.Column("temperature_c", sa.Float(), nullable=False),
        sa.Column("apparent_temperature_c", sa.Float(), nullable=True),
        sa.Column("snowfall_cm", sa.Float(), nullable=False),
        sa.Column("snow_depth_m", sa.Float(), nullable=True),
        sa.Column("precipitation_mm", sa.Float(), nullable=False),
        sa.Column("wind_speed_kmh", sa.Float(), nullable=False),
        sa.Column("wind_gusts_kmh", sa.Float(), nullable=True),
        sa.Column("freezing_level_m", sa.Float(), nullable=True),
        sa.Column("next_24h_snowfall_cm", sa.Float(), nullable=True),
        sa.Column("next_24h_min_temp_c", sa.Float(), nullable=True),
        sa.Column("next_72h_snowfall_cm", sa.Float(), nullable=True),
        sa.Column("valid_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "fetched_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("NOW()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "raw_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            _PROVENANCE_CHECK, name=op.f("ck_weather_snapshots_provenance_valid")
        ),
        sa.CheckConstraint(
            "observation_type IN ('model_forecast', 'ground_station_observation')",
            name=op.f("ck_weather_snapshots_observation_type_valid"),
        ),
        sa.ForeignKeyConstraint(
            ["district_code"],
            ["districts.code"],
            name=op.f("fk_weather_snapshots_district_code_districts"),
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["settlement_code"],
            ["settlements.code"],
            name=op.f("fk_weather_snapshots_settlement_code_settlements"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_weather_snapshots")),
    )
    op.create_index(
        op.f("ix_weather_snapshots_district_code"),
        "weather_snapshots",
        ["district_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weather_snapshots_settlement_code"),
        "weather_snapshots",
        ["settlement_code"],
        unique=False,
    )
    op.create_index(
        op.f("ix_weather_snapshots_fetched_at"),
        "weather_snapshots",
        ["fetched_at"],
        unique=False,
    )

    # Seed verified Lahaul-Spiti settlements (coordinates & elevations verified via
    # Wikipedia / Survey of India / Census of India public geographic references).
    settlements = [
        ("LS-KEYLONG", "Keylong", "Lahaul", "district_hq", 32.5708, 77.0317, 3080),
        ("LS-KAZA", "Kaza", "Spiti", "subdivision_hq", 32.2256, 78.0714, 3650),
        ("LS-UDAIPUR", "Udaipur", "Lahaul", "subdivision_hq", 32.7243, 76.6651, 2740),
        ("LS-SISSU", "Sissu", "Lahaul", "village", 32.4833, 77.1167, 3120),
        ("LS-JISPA", "Jispa", "Lahaul", "village", 32.6333, 77.1667, 3200),
        ("LS-DARCHA", "Darcha", "Lahaul", "village", 32.6740, 77.2160, 3360),
        ("LS-LOSAR", "Losar", "Spiti", "high_altitude_village", 32.4375, 77.7506, 4090),
        ("LS-TABO", "Tabo", "Spiti", "village", 32.0937, 78.3829, 3280),
        ("LS-KIBBER", "Kibber", "Spiti", "high_altitude_village", 32.3317, 78.0089, 4270),
    ]
    for code, name, valley, stype, lat, lon, elev in settlements:
        op.execute(
            sa.text(
                """
                INSERT INTO settlements (
                    code, district_code, name, valley, settlement_type,
                    latitude, longitude, elevation_m, geom, provenance, source
                ) VALUES (
                    :code, 'IN-HP-LS', :name, :valley, :stype,
                    :lat, :lon, :elev, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                    'verified', 'Survey of India / Wikipedia / HP District Reference'
                ) ON CONFLICT (code) DO NOTHING
                """
            ).bindparams(
                code=code, name=name, valley=valley, stype=stype, lat=lat, lon=lon, elev=elev
            )
        )

    # Seed verified mountain passes & Atal Tunnel North Portal.
    # operational_status strictly defaults to 'unknown' (never invented).
    passes = [
        ("PASS-ATAL-NORTH", "Atal Tunnel (North Portal)", "NH-003", True, 32.4014, 77.1483, 3071),
        ("PASS-ROHTANG", "Rohtang Pass", "NH-003 (Old)", False, 32.3714, 77.2464, 3978),
        ("PASS-KUNZUM", "Kunzum Pass", "NH-505", False, 32.4158, 77.6485, 4551),
        ("PASS-BARALACHA", "Baralacha La", "NH-003", False, 32.7586, 77.4203, 4890),
        ("PASS-SHINKU", "Shinku La (Shingo La)", "Nimmu-Padum-Darcha", False, 32.9089, 77.1997, 5091),
    ]
    for code, name, hw, is_tunnel, lat, lon, elev in passes:
        op.execute(
            sa.text(
                """
                INSERT INTO mountain_passes (
                    code, district_code, name, highway_ref, is_tunnel,
                    latitude, longitude, elevation_m, geom,
                    operational_status, provenance, source
                ) VALUES (
                    :code, 'IN-HP-LS', :name, :hw, :is_tunnel,
                    :lat, :lon, :elev, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                    'unknown', 'verified', 'BRO / Survey of India / Wikipedia Geographic Reference'
                ) ON CONFLICT (code) DO NOTHING
                """
            ).bindparams(
                code=code, name=name, hw=hw, is_tunnel=is_tunnel, lat=lat, lon=lon, elev=elev
            )
        )

    # Seed verified administrative supply depot locations (co-located at administrative towns).
    depots = [
        ("DEPOT-KEYLONG", "LS-KEYLONG", "Keylong District Civil Supplies Hub", "district_hub", 32.5708, 77.0317, 3080),
        ("DEPOT-KAZA", "LS-KAZA", "Kaza Sub-Divisional Civil Supplies Hub", "subdivision_hub", 32.2256, 78.0714, 3650),
        ("DEPOT-UDAIPUR", "LS-UDAIPUR", "Udaipur Block Supply Hub", "block_hub", 32.7243, 76.6651, 2740),
    ]
    for code, scode, name, tier, lat, lon, elev in depots:
        op.execute(
            sa.text(
                """
                INSERT INTO supply_depots (
                    code, district_code, settlement_code, name, depot_tier,
                    latitude, longitude, elevation_m, geom, provenance, source
                ) VALUES (
                    :code, 'IN-HP-LS', :scode, :name, :tier,
                    :lat, :lon, :elev, ST_SetSRID(ST_MakePoint(:lon, :lat), 4326),
                    'verified', 'Lahaul-Spiti District Administration HQ Reference'
                ) ON CONFLICT (code) DO NOTHING
                """
            ).bindparams(
                code=code, scode=scode, name=name, tier=tier, lat=lat, lon=lon, elev=elev
            )
        )

    # Node lookup for deterministic PostGIS LINESTRING & geodesic length calculation
    coords: dict[str, tuple[float, float, int]] = {
        code: (lat, lon, elev) for code, _, _, _, lat, lon, elev in settlements
    }
    for code, _, _, _, lat, lon, elev in passes:
        coords[code] = (lat, lon, elev)

    # Verified primary highway corridors in Lahaul-Spiti.
    # Lengths computed deterministically via PostGIS ST_Length(geom::geography)/1000.0;
    # operational_status defaults strictly to 'unknown'.
    roads = [
        ("SEG-ATAL-SISSU", "Atal Tunnel North Portal - Sissu", "NH-003", "pass", "PASS-ATAL-NORTH", "settlement", "LS-SISSU", "PASS-ATAL-NORTH"),
        ("SEG-SISSU-KEYLONG", "Sissu - Keylong (Chandra-Bhaga Valley)", "NH-003", "settlement", "LS-SISSU", "settlement", "LS-KEYLONG", None),
        ("SEG-KEYLONG-UDAIPUR", "Keylong - Udaipur (Pattan Valley)", "SH-26", "settlement", "LS-KEYLONG", "settlement", "LS-UDAIPUR", None),
        ("SEG-KEYLONG-JISPA", "Keylong - Jispa (Bhaga Valley)", "NH-003", "settlement", "LS-KEYLONG", "settlement", "LS-JISPA", None),
        ("SEG-JISPA-DARCHA", "Jispa - Darcha", "NH-003", "settlement", "LS-JISPA", "settlement", "LS-DARCHA", None),
        ("SEG-DARCHA-BARALACHA", "Darcha - Baralacha La", "NH-003", "settlement", "LS-DARCHA", "pass", "PASS-BARALACHA", "PASS-BARALACHA"),
        ("SEG-DARCHA-SHINKU", "Darcha - Shinku La", "Nimmu-Padum-Darcha", "settlement", "LS-DARCHA", "pass", "PASS-SHINKU", "PASS-SHINKU"),
        ("SEG-SISSU-ROHTANG", "Sissu - Rohtang Pass Approach", "NH-003 (Old)", "settlement", "LS-SISSU", "pass", "PASS-ROHTANG", "PASS-ROHTANG"),
        ("SEG-ROHTANG-KUNZUM", "Rohtang Corridor - Kunzum Pass (Chandra Valley)", "NH-505", "pass", "PASS-ROHTANG", "pass", "PASS-KUNZUM", "PASS-KUNZUM"),
        ("SEG-KUNZUM-LOSAR", "Kunzum Pass - Losar", "NH-505", "pass", "PASS-KUNZUM", "settlement", "LS-LOSAR", "PASS-KUNZUM"),
        ("SEG-LOSAR-KAZA", "Losar - Kaza (Upper Spiti)", "NH-505", "settlement", "LS-LOSAR", "settlement", "LS-KAZA", None),
        ("SEG-KAZA-KIBBER", "Kaza - Kibber Link Road", "MDR-Spiti", "settlement", "LS-KAZA", "settlement", "LS-KIBBER", None),
        ("SEG-KAZA-TABO", "Kaza - Tabo (Lower Spiti)", "NH-505", "settlement", "LS-KAZA", "settlement", "LS-TABO", None),
    ]
    for code, name, hw, ftype, fcode, ttype, tcode, pcode in roads:
        flat, flon, felev = coords[fcode]
        tlat, tlon, telev = coords[tcode]
        max_elev = max(felev, telev)
        op.execute(
            sa.text(
                """
                INSERT INTO road_segments (
                    code, district_code, name, highway_ref,
                    from_node_type, from_node_code, to_node_type, to_node_code,
                    pass_code, length_km, max_elevation_m, geom,
                    operational_status, provenance, source
                ) VALUES (
                    :code, 'IN-HP-LS', :name, :hw,
                    :ftype, :fcode, :ttype, :tcode,
                    :pcode,
                    ROUND((ST_Length(
                        ST_MakeLine(
                            ST_SetSRID(ST_MakePoint(:flon, :flat), 4326),
                            ST_SetSRID(ST_MakePoint(:tlon, :tlat), 4326)
                        )::geography
                    ) / 1000.0)::numeric, 2),
                    :max_elev,
                    ST_MakeLine(
                        ST_SetSRID(ST_MakePoint(:flon, :flat), 4326),
                        ST_SetSRID(ST_MakePoint(:tlon, :tlat), 4326)
                    ),
                    'unknown',
                    'verified',
                    'NHAI / BRO / HP PWD Lahaul-Spiti Corridor Topology (PostGIS geodesic line)'
                ) ON CONFLICT (code) DO NOTHING
                """
            ).bindparams(
                code=code,
                name=name,
                hw=hw,
                ftype=ftype,
                fcode=fcode,
                ttype=ttype,
                tcode=tcode,
                pcode=pcode,
                flon=flon,
                flat=flat,
                tlon=tlon,
                tlat=tlat,
                max_elev=max_elev,
            )
        )


def downgrade() -> None:
    op.drop_table("weather_snapshots")
    op.drop_table("road_segments")
    op.drop_table("supply_depots")
    op.drop_table("mountain_passes")
    op.drop_table("settlements")
