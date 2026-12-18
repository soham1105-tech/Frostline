"""Open-Meteo elevation-aware forecast client and deterministic payload parser."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx

OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"

CURRENT_VARIABLES = (
    "temperature_2m,apparent_temperature,precipitation,snowfall,wind_speed_10m,wind_gusts_10m"
)
HOURLY_VARIABLES = (
    "temperature_2m,apparent_temperature,precipitation,snowfall,snow_depth,"
    "wind_speed_10m,wind_gusts_10m,freezing_level_height"
)


async def fetch_open_meteo_forecast(
    lat: float,
    lon: float,
    elevation_m: int | None = None,
    timeout_seconds: float = 15.0,
) -> dict[str, Any]:
    """Fetch elevation-downscaled winter weather forecast from Open-Meteo."""
    params: dict[str, Any] = {
        "latitude": round(lat, 5),
        "longitude": round(lon, 5),
        "current": CURRENT_VARIABLES,
        "hourly": HOURLY_VARIABLES,
        "forecast_days": 3,
        "timezone": "UTC",
    }
    if elevation_m is not None:
        params["elevation"] = elevation_m

    async with httpx.AsyncClient(timeout=timeout_seconds) as client:
        response = await client.get(OPEN_METEO_FORECAST_URL, params=params)
        response.raise_for_status()
        return response.json()


def _parse_iso_utc(raw_time: str | None) -> datetime:
    if not raw_time:
        return datetime.now(UTC)
    parsed = datetime.fromisoformat(raw_time)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _first_non_null(values: list[Any] | None) -> float | None:
    if not values:
        return None
    for v in values:
        if v is not None:
            return float(v)
    return None


def parse_open_meteo_payload(payload: dict[str, Any]) -> dict[str, Any]:
    """Parse raw Open-Meteo JSON into normalized winter weather fields."""
    current = payload.get("current") or {}
    hourly = payload.get("hourly") or {}

    hourly_times: list[str] = hourly.get("time") or []
    hourly_temp: list[float | None] = hourly.get("temperature_2m") or []
    hourly_snow: list[float | None] = hourly.get("snowfall") or []
    hourly_snow_depth: list[float | None] = hourly.get("snow_depth") or []
    hourly_freezing: list[float | None] = hourly.get("freezing_level_height") or []

    current_time_str = current.get("time")
    start_idx = 0
    if current_time_str and current_time_str in hourly_times:
        start_idx = hourly_times.index(current_time_str)

    window_24_snow = [float(v) for v in hourly_snow[start_idx : start_idx + 24] if v is not None]
    window_72_snow = [float(v) for v in hourly_snow[start_idx : start_idx + 72] if v is not None]
    window_24_temp = [float(v) for v in hourly_temp[start_idx : start_idx + 24] if v is not None]

    freezing_level = (
        float(hourly_freezing[start_idx])
        if start_idx < len(hourly_freezing) and hourly_freezing[start_idx] is not None
        else _first_non_null(hourly_freezing)
    )
    snow_depth = (
        float(hourly_snow_depth[start_idx])
        if start_idx < len(hourly_snow_depth) and hourly_snow_depth[start_idx] is not None
        else _first_non_null(hourly_snow_depth)
    )

    temp_c = current.get("temperature_2m")
    if temp_c is None:
        temp_c = _first_non_null(hourly_temp)
    if temp_c is None:
        raise ValueError("Open-Meteo response missing temperature_2m.")

    return {
        "dem_elevation_m": (
            float(payload["elevation"]) if payload.get("elevation") is not None else None
        ),
        "temperature_c": float(temp_c),
        "apparent_temperature_c": (
            float(current["apparent_temperature"])
            if current.get("apparent_temperature") is not None
            else None
        ),
        "snowfall_cm": float(current.get("snowfall") or 0.0),
        "snow_depth_m": snow_depth,
        "precipitation_mm": float(current.get("precipitation") or 0.0),
        "wind_speed_kmh": float(current.get("wind_speed_10m") or 0.0),
        "wind_gusts_kmh": (
            float(current["wind_gusts_10m"])
            if current.get("wind_gusts_10m") is not None
            else None
        ),
        "freezing_level_m": freezing_level,
        "next_24h_snowfall_cm": round(sum(window_24_snow), 2) if window_24_snow else 0.0,
        "next_24h_min_temp_c": round(min(window_24_temp), 2) if window_24_temp else None,
        "next_72h_snowfall_cm": round(sum(window_72_snow), 2) if window_72_snow else 0.0,
        "valid_at": _parse_iso_utc(current_time_str),
        "raw_metadata": {
            "provider": "open-meteo",
            "api_endpoint": OPEN_METEO_FORECAST_URL,
            "timezone": payload.get("timezone", "UTC"),
            "hourly_points": len(hourly_times),
            "notice": "Model-assimilated weather forecast; not a physical ground-station sensor.",
        },
    }
