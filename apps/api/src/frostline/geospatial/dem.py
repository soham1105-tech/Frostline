"""Real Elevation DEM service backed by Registry of Open Data on AWS (Terrarium Tiles).

Source: https://registry.opendata.aws/terrain-tiles/
Tile URL: https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png
Decoding formula (Mapzen/AWS Terrarium spec):
    elevation_m = (R * 256.0 + G + B / 256.0) - 32768.0

Never fabricates synthetic terrain heights: serves verified AWS Open Data elevation grids
cached per district (with SHA-256 integrity hash) or returns 503 if unavailable.
"""

from __future__ import annotations

import hashlib
import io
import json
import math
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
from fastapi import status
from PIL import Image
from pydantic import BaseModel

from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance

AWS_TERRARIUM_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png"
DEM_CACHE_DIR = Path(__file__).resolve().parent / "data"

# Verified geographic bounding boxes for supported Himalayan operational districts
DISTRICT_DEM_BOUNDS: dict[str, dict[str, float]] = {
    "IN-HP-LS": {
        "south": 32.00,
        "north": 32.98,
        "west": 76.55,
        "east": 78.55,
    }
}


class DemGridBounds(BaseModel):
    south: float
    north: float
    west: float
    east: float


class DemGridResponse(BaseModel):
    district_code: str
    provenance: DataProvenance
    source: str
    dataset_url: str
    zoom: int
    rows: int
    cols: int
    bounds: DemGridBounds
    min_elevation_m: float
    max_elevation_m: float
    sha256: str
    fetched_at: str
    # Row-major elevations in meters from north (row 0) to south (row rows-1), west to east
    elevations_m: list[float]


def _latlon_to_tile_xy_float(lat: float, lon: float, zoom: int) -> tuple[float, float]:
    n = 2.0**zoom
    x = (lon + 180.0) / 360.0 * n
    lat_rad = math.radians(lat)
    y = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    return x, y


def _decode_terrarium_rgb(r: int, g: int, b: int) -> float:
    return (r * 256.0 + g + b / 256.0) - 32768.0


def _cache_path(district_code: str) -> Path:
    safe = "".join(c for c in district_code if c.isalnum() or c in "-_")
    return DEM_CACHE_DIR / f"dem_{safe.lower()}_aws_terrarium.json"


async def fetch_and_cache_aws_dem_grid(
    district_code: str,
    *,
    zoom: int = 9,
    rows: int = 96,
    cols: int = 144,
) -> DemGridResponse:
    """Download real AWS Open Data Terrarium elevation tiles and sample an elevation-true grid."""
    bounds_dict = DISTRICT_DEM_BOUNDS.get(district_code)
    if bounds_dict is None:
        raise AppError(
            code="dem_district_unsupported",
            message=f"No DEM bounding box configured for district '{district_code}'.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    west, east = bounds_dict["west"], bounds_dict["east"]
    south, north = bounds_dict["south"], bounds_dict["north"]

    x_min_f, y_min_f = _latlon_to_tile_xy_float(north, west, zoom)
    x_max_f, y_max_f = _latlon_to_tile_xy_float(south, east, zoom)
    x_start, x_end = int(math.floor(x_min_f)), int(math.floor(x_max_f))
    y_start, y_end = int(math.floor(y_min_f)), int(math.floor(y_max_f))

    tiles: dict[tuple[int, int], Image.Image] = {}
    async with httpx.AsyncClient(timeout=20.0) as client:
        for tx in range(x_start, x_end + 1):
            for ty in range(y_start, y_end + 1):
                url = AWS_TERRARIUM_URL.format(z=zoom, x=tx, y=ty)
                resp = await client.get(url)
                resp.raise_for_status()
                img = Image.open(io.BytesIO(resp.content)).convert("RGB")
                tiles[(tx, ty)] = img

    elevations: list[float] = []
    for r_idx in range(rows):
        # Row 0 = north, Row rows-1 = south
        lat = north - (r_idx / (rows - 1)) * (north - south)
        for c_idx in range(cols):
            lon = west + (c_idx / (cols - 1)) * (east - west)
            fx, fy = _latlon_to_tile_xy_float(lat, lon, zoom)
            tx = int(math.floor(fx))
            ty = int(math.floor(fy))
            tile_img = tiles[(tx, ty)]
            px = min(tile_img.width - 1, max(0, int((fx - tx) * tile_img.width)))
            py = min(tile_img.height - 1, max(0, int((fy - ty) * tile_img.height)))
            r_val, g_val, b_val = tile_img.getpixel((px, py))
            elev_m = round(_decode_terrarium_rgb(int(r_val), int(g_val), int(b_val)), 1)
            elevations.append(elev_m)

    raw_bytes = json.dumps(elevations, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(raw_bytes).hexdigest()

    payload = DemGridResponse(
        district_code=district_code,
        provenance=DataProvenance.VERIFIED,
        source=(
            "Registry of Open Data on AWS — Terrain Tiles (Terrarium PNG, "
            "SRTM 30m / ALOS / GMTED elevation mosaic)"
        ),
        dataset_url="https://registry.opendata.aws/terrain-tiles/",
        zoom=zoom,
        rows=rows,
        cols=cols,
        bounds=DemGridBounds(**bounds_dict),
        min_elevation_m=min(elevations),
        max_elevation_m=max(elevations),
        sha256=digest,
        fetched_at=datetime.now(UTC).isoformat(),
        elevations_m=elevations,
    )

    DEM_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    _cache_path(district_code).write_text(
        json.dumps(payload.model_dump(mode="json"), separators=(",", ":")),
        encoding="utf-8",
    )
    return payload


def load_cached_dem_grid(district_code: str) -> DemGridResponse | None:
    path = _cache_path(district_code)
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return DemGridResponse(**data)


async def get_district_dem_grid(district_code: str) -> DemGridResponse:
    """Return verified cached AWS Open Data DEM grid, or fetch live if not yet cached."""
    cached = load_cached_dem_grid(district_code)
    if cached is not None:
        return cached
    try:
        return await fetch_and_cache_aws_dem_grid(district_code)
    except AppError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise AppError(
            code="dem_unavailable",
            message=(
                "Verified AWS Open Data elevation tiles are currently unreachable and no local "
                "DEM cache exists for this district."
            ),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        ) from exc
