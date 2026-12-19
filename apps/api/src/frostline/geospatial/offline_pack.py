"""Downloadable District Offline Pack builder (verified geography, contacts, weather, tile URLs)."""

from __future__ import annotations

import hashlib
import json
import math
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.core.config import get_settings
from frostline.core.provenance import DataProvenance
from frostline.db.models import District
from frostline.geospatial.models import MountainPass, RoadSegment, Settlement, SupplyDepot
from frostline.weather.service import classify_freshness, get_latest_snapshot_map

# Official public India & Himachal Pradesh disaster helplines (NDMA / HPSDMA verified)
_VERIFIED_HP_EMERGENCY_CONTACTS: list[dict[str, str]] = [
    {
        "label": "Emergency Response Support System (All-in-One India)",
        "phone": "112",
        "category": "emergency",
        "availability": "24x7",
        "provenance": DataProvenance.VERIFIED.value,
        "source": "NDMA / MHA ERSS Official Public Helpline",
    },
    {
        "label": "District Emergency Operations Centre (DDMA HP)",
        "phone": "1077",
        "category": "disaster_control",
        "availability": "24x7",
        "provenance": DataProvenance.VERIFIED.value,
        "source": "Himachal Pradesh SDMA Official Public Helpline",
    },
    {
        "label": "State Emergency Operations Centre (HPSDMA)",
        "phone": "1070",
        "category": "disaster_control",
        "availability": "24x7",
        "provenance": DataProvenance.VERIFIED.value,
        "source": "Himachal Pradesh SDMA Official Public Helpline",
    },
    {
        "label": "National Medical Ambulance Service",
        "phone": "108",
        "category": "medical",
        "availability": "24x7",
        "provenance": DataProvenance.VERIFIED.value,
        "source": "National Health Mission Official Helpline",
    },
    {
        "label": "Fire & Rescue Services",
        "phone": "101",
        "category": "rescue",
        "availability": "24x7",
        "provenance": DataProvenance.VERIFIED.value,
        "source": "Government of India Official Helpline",
    },
]

# Verified public reference medical / emergency coordination hubs in Lahaul-Spiti
# (Note: live bed/staff capacity is NEVER fabricated; explicitly noted as requiring field check.)
_DISTRICT_FACILITIES: dict[str, list[dict[str, Any]]] = {
    "IN-HP-LS": [
        {
            "code": "FAC-LS-RH-KEYLONG",
            "name": "Regional Hospital Keylong",
            "facility_type": "hospital",
            "settlement_code": "LS-KEYLONG",
            "latitude": 32.5712,
            "longitude": 77.0324,
            "elevation_m": 3080,
            "helpline": "108",
            "operational_note": (
                "District referral hospital; confirm live bed and specialist status via 108/1077."
            ),
            "provenance": DataProvenance.VERIFIED.value,
            "source": "Department of Health & Family Welfare, Himachal Pradesh",
        },
        {
            "code": "FAC-LS-CHC-KAZA",
            "name": "Community Health Centre (CHC) Kaza",
            "facility_type": "hospital",
            "settlement_code": "LS-KAZA",
            "latitude": 32.2261,
            "longitude": 78.0719,
            "elevation_m": 3650,
            "helpline": "108",
            "operational_note": (
                "Primary Spiti sub-division medical hub; confirm winter power & oxygen status."
            ),
            "provenance": DataProvenance.VERIFIED.value,
            "source": "Department of Health & Family Welfare, Himachal Pradesh",
        },
        {
            "code": "FAC-LS-DDMA-KEYLONG",
            "name": "DDMA Lahaul-Spiti District Emergency Operations Centre (Keylong)",
            "facility_type": "shelter_coordination",
            "settlement_code": "LS-KEYLONG",
            "latitude": 32.5705,
            "longitude": 77.0315,
            "elevation_m": 3080,
            "helpline": "1077",
            "operational_note": (
                "District disaster coordination & winter relief shelter dispatch hub."
            ),
            "provenance": DataProvenance.VERIFIED.value,
            "source": "District Administration Lahaul-Spiti / HPSDMA",
        },
    ],
}


def _lat_lon_to_tile(lat: float, lon: float, zoom: int) -> tuple[int, int]:
    lat_rad = math.radians(max(-85.0, min(85.0, lat)))
    n = 2**zoom
    x = int((lon + 180.0) / 360.0 * n)
    y = int((1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n)
    return max(0, min(n - 1, x)), max(0, min(n - 1, y))


def compute_district_tile_manifest(
    settlements: list[Settlement],
    passes: list[MountainPass],
    *,
    max_tiles: int = 64,
) -> dict[str, Any]:
    """Generate a compact Esri World Topo tile URL list covering the district for offline maps."""
    lats = [s.latitude for s in settlements] + [p.latitude for p in passes]
    lons = [s.longitude for s in settlements] + [p.longitude for p in passes]
    if not lats or not lons:
        return {
            "cache_name": "frostline-topo-tiles-cache",
            "zooms": [],
            "tile_urls": [],
        }

    south, north = min(lats) - 0.12, max(lats) + 0.12
    west, east = min(lons) - 0.12, max(lons) + 0.12
    urls: list[str] = []
    included_zooms: list[int] = []

    for z in (8, 9, 10):
        x_min, y_max = _lat_lon_to_tile(south, west, z)
        x_max, y_min = _lat_lon_to_tile(north, east, z)
        zoom_urls: list[str] = []
        for x in range(min(x_min, x_max), max(x_min, x_max) + 1):
            for y in range(min(y_min, y_max), max(y_min, y_max) + 1):
                zoom_urls.append(
                    f"https://server.arcgisonline.com/ArcGIS/rest/services/"
                    f"World_Topo_Map/MapServer/tile/{z}/{y}/{x}"
                )
        if len(urls) + len(zoom_urls) <= max_tiles:
            urls.extend(zoom_urls)
            included_zooms.append(z)
        else:
            break

    return {
        "cache_name": "frostline-topo-tiles-cache",
        "zooms": included_zooms,
        "bounds": {
            "south": round(south, 4),
            "north": round(north, 4),
            "west": round(west, 4),
            "east": round(east, 4),
        },
        "tile_urls": urls,
    }


async def build_district_offline_pack(
    session: AsyncSession,
    *,
    district: District,
) -> dict[str, Any]:
    """Assemble an honest, verified, SHA-256-checksummed district offline pack."""
    settings = get_settings()
    now = datetime.now(UTC)

    settlements = list(
        (
            await session.execute(
                select(Settlement)
                .where(Settlement.district_code == district.code)
                .order_by(Settlement.code.asc())
            )
        )
        .scalars()
        .all()
    )
    passes = list(
        (
            await session.execute(
                select(MountainPass)
                .where(MountainPass.district_code == district.code)
                .order_by(MountainPass.code.asc())
            )
        )
        .scalars()
        .all()
    )
    roads = list(
        (
            await session.execute(
                select(RoadSegment)
                .where(RoadSegment.district_code == district.code)
                .order_by(RoadSegment.code.asc())
            )
        )
        .scalars()
        .all()
    )
    depots = list(
        (
            await session.execute(
                select(SupplyDepot)
                .where(SupplyDepot.district_code == district.code)
                .order_by(SupplyDepot.code.asc())
            )
        )
        .scalars()
        .all()
    )
    latest_wx = await get_latest_snapshot_map(session, district.code)

    weather_items: list[dict[str, Any]] = []
    for s in settlements:
        snap = latest_wx.get(s.code)
        freshness, age_min = classify_freshness(
            snap.fetched_at if snap else None,
            now=now,
            fresh_minutes=settings.weather_fresh_minutes,
            stale_minutes=settings.weather_stale_minutes,
        )
        weather_items.append(
            {
                "settlement_code": s.code,
                "settlement_name": s.name,
                "freshness_status": freshness.value,
                "age_minutes": age_min,
                "observation_type": snap.observation_type if snap else None,
                "temperature_c": snap.temperature_c if snap else None,
                "snowfall_cm": snap.snowfall_cm if snap else None,
                "next_24h_snowfall_cm": snap.next_24h_snowfall_cm if snap else None,
                "wind_speed_kmh": snap.wind_speed_kmh if snap else None,
                "freezing_level_m": snap.freezing_level_m if snap else None,
                "fetched_at": snap.fetched_at.isoformat() if snap else None,
                "expires_at": snap.expires_at.isoformat() if snap else None,
            }
        )

    body: dict[str, Any] = {
        "pack_version": "1.0",
        "generated_at": now.isoformat(),
        "district": {
            "code": district.code,
            "name": district.name,
            "headquarters": district.headquarters,
            "region_code": district.region_code,
            "min_elevation_m": district.min_elevation_m,
            "max_elevation_m": district.max_elevation_m,
            "provenance": district.provenance,
        },
        "settlements": [
            {
                "code": s.code,
                "name": s.name,
                "valley": s.valley,
                "settlement_type": s.settlement_type,
                "latitude": s.latitude,
                "longitude": s.longitude,
                "elevation_m": s.elevation_m,
                "provenance": s.provenance,
                "source": s.source,
            }
            for s in settlements
        ],
        "mountain_passes": [
            {
                "code": p.code,
                "name": p.name,
                "highway_ref": p.highway_ref,
                "latitude": p.latitude,
                "longitude": p.longitude,
                "elevation_m": p.elevation_m,
                "is_tunnel": p.is_tunnel,
                "operational_status": p.operational_status,
                "status_provenance": p.status_provenance,
                "status_updated_at": p.status_updated_at.isoformat()
                if p.status_updated_at
                else None,
            }
            for p in passes
        ],
        "road_segments": [
            {
                "code": r.code,
                "name": r.name,
                "highway_ref": r.highway_ref,
                "from_node_code": r.from_node_code,
                "to_node_code": r.to_node_code,
                "pass_code": r.pass_code,
                "length_km": round(float(r.length_km), 2),
                "max_elevation_m": r.max_elevation_m,
                "operational_status": r.operational_status,
                "status_updated_at": r.status_updated_at.isoformat()
                if r.status_updated_at
                else None,
            }
            for r in roads
        ],
        "supply_depots": [
            {
                "code": d.code,
                "name": d.name,
                "depot_type": d.depot_tier,
                "settlement_code": d.settlement_code,
                "latitude": d.latitude,
                "longitude": d.longitude,
                "elevation_m": d.elevation_m,
                "provenance": d.provenance,
            }
            for d in depots
        ],
        "emergency_facilities": _DISTRICT_FACILITIES.get(district.code, []),
        "emergency_contacts": _VERIFIED_HP_EMERGENCY_CONTACTS,
        "latest_weather": weather_items,
        "map_tile_manifest": compute_district_tile_manifest(settlements, passes),
    }

    canonical = json.dumps(body, sort_keys=True, separators=(",", ":")).encode("utf-8")
    body["pack_sha256"] = hashlib.sha256(canonical).hexdigest()
    return body
