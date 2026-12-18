"""Unit tests for verified AWS Open Data Terrarium DEM grid decoding and cache."""

from __future__ import annotations

from frostline.geospatial.dem import (
    _decode_terrarium_rgb,
    load_cached_dem_grid,
)


def test_terrarium_rgb_decoding_matches_official_spec() -> None:
    # Sea level (0m) = RGB(128, 0, 0) -> (128*256 + 0 + 0) - 32768 = 0.0
    assert _decode_terrarium_rgb(128, 0, 0) == 0.0
    # 4551m (Kunzum Pass approx): 32768 + 4551 = 37319 = 145*256 + 199
    assert _decode_terrarium_rgb(145, 199, 0) == 4551.0


def test_cached_lahaul_spiti_aws_dem_grid_integrity() -> None:
    dem = load_cached_dem_grid("IN-HP-LS")
    assert dem is not None
    assert dem.district_code == "IN-HP-LS"
    assert dem.provenance.value == "verified"
    assert "AWS" in dem.source
    assert dem.rows == 96
    assert dem.cols == 144
    assert len(dem.elevations_m) == 96 * 144
    assert dem.min_elevation_m < 1500.0
    assert dem.max_elevation_m > 6500.0
    assert len(dem.sha256) == 64
