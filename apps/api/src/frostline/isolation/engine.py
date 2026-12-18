"""Pure deterministic, explainable Winter Isolation Risk Engine.

Weighted composite scoring structure adapted from MIT-licensed
Hirakhyzer/disaster-response-intelligence-platform (exposure.py / alerts.py)
and extended for Himalayan snowpack, freezing-level, pass cut-vertices, and
explicit missing-data confidence accounting.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime
from typing import Any

from frostline.core.provenance import DataProvenance
from frostline.geospatial.models import (
    MountainPass,
    OperationalStatus,
    RoadSegment,
    Settlement,
    SupplyDepot,
)
from frostline.geospatial.schemas import RoadConnectivityResponse
from frostline.isolation.schemas import FactorContribution, SettlementIsolationResponse
from frostline.resources.models import SettlementDemographics
from frostline.weather.models import WeatherSnapshot
from frostline.weather.schemas import FreshnessStatus
from frostline.weather.service import classify_freshness

METHODOLOGY_VERSION = "frostline-winter-isolation-v1.0"

ISOLATION_WEIGHTS: dict[str, float] = {
    "weather_severity": 0.35,
    "terrain_exposure": 0.20,
    "road_connectivity": 0.30,
    "population_vulnerability": 0.15,
}

RISK_BANDS: dict[str, float] = {
    "moderate_min": 30.0,
    "high_min": 55.0,
    "critical_min": 75.0,
}

SURVIVAL_THRESHOLDS_DAYS: dict[str, float] = {
    "critical_max": 3.0,
    "warning_max": 7.0,
    "watch_max": 14.0,
}

SURVIVAL_BASELINES: dict[str, Any] = {
    "food_kg_per_person_day": 0.65,
    "food_standard": "Sphere Humanitarian ~2,100 kcal/person/day dry-ration equivalent",
    "drinking_water_liters_per_person_day": 15.0,
    "water_standard": "Sphere Humanitarian 15 L/person/day survival minimum",
    "water_freeze_risk_temp_c": -2.0,
    "heating_fuel_kwh_per_household_day_at_0c": 12.0,
    "heating_thermal_slope_per_deg_below_0c": 0.045,
    "heating_thermal_multiplier_max": 2.5,
    "medicine_base_patient_days_per_person": 0.04,
    "medicine_chronic_weight": 1.0,
    "medicine_elderly_weight": 0.15,
    "medicine_child_u5_weight": 0.10,
    "medicine_hypothermia_cold_threshold_c": -10.0,
    "medicine_hypothermia_multiplier": 1.25,
}


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def _score_weather(
    settlement: Settlement,
    snapshot: WeatherSnapshot | None,
    freshness: FreshnessStatus,
) -> tuple[float, bool, float, str, list[str]]:
    """Return (raw_0_100, available, confidence_penalty, explanation, limitations)."""
    if snapshot is None:
        return (
            0.0,
            False,
            0.35,
            "No weather forecast ingested yet; weather severity not fabricated.",
            ["Weather data unavailable; run /api/v1/weather/sync to ingest Open-Meteo forecast."],
        )

    limitations: list[str] = []
    penalty = 0.0
    if freshness == FreshnessStatus.STALE:
        penalty = 0.12
        limitations.append("Weather forecast is stale (>60 min old); confidence reduced.")
    elif freshness == FreshnessStatus.EXPIRED:
        penalty = 0.25
        limitations.append(
            "Weather forecast is expired (>6 h old); confidence significantly reduced."
        )

    snow_24 = float(snapshot.next_24h_snowfall_cm or snapshot.snowfall_cm or 0.0)
    snow_72 = float(snapshot.next_72h_snowfall_cm or snow_24)
    min_temp = float(
        snapshot.next_24h_min_temp_c
        if snapshot.next_24h_min_temp_c is not None
        else snapshot.temperature_c
    )
    gusts = float(snapshot.wind_gusts_kmh or snapshot.wind_speed_kmh or 0.0)
    snow_depth_m = float(snapshot.snow_depth_m or 0.0)

    # Sub-components (max 100): snowfall (40), extreme cold (25), wind (20), snowpack (15)
    snow_pts = _clamp((snow_24 / 30.0) * 30.0 + (snow_72 / 60.0) * 10.0, 0.0, 40.0)
    cold_pts = _clamp((max(0.0, -min_temp) / 25.0) * 25.0, 0.0, 25.0)
    wind_pts = _clamp((gusts / 70.0) * 20.0, 0.0, 20.0)
    below_freeze = (
        1.0
        if (
            snapshot.freezing_level_m is not None
            and settlement.elevation_m >= snapshot.freezing_level_m
        )
        else 0.0
    )
    pack_pts = _clamp((snow_depth_m / 1.5) * 10.0 + below_freeze * 5.0, 0.0, 15.0)
    raw = round(_clamp(snow_pts + cold_pts + wind_pts + pack_pts), 2)

    explanation = (
        f"Open-Meteo forecast ({freshness.value}): 24h snowfall {snow_24:.1f} cm, "
        f"min temp {min_temp:.1f}°C, gusts {gusts:.1f} km/h, snow depth {snow_depth_m:.2f} m."
    )
    return raw, True, penalty, explanation, limitations


def _score_terrain(
    settlement: Settlement,
    roads: list[RoadSegment],
) -> tuple[float, str]:
    adjacent_max_elev = max(
        (
            r.max_elevation_m
            for r in roads
            if r.from_node_code == settlement.code or r.to_node_code == settlement.code
        ),
        default=settlement.elevation_m,
    )
    # Normalize Himalayan winter exposure: settlement elevation 2500m..4500m (60 pts)
    # + corridor pass elevation 2800m..5000m (40 pts)
    elev_pts = _clamp(((settlement.elevation_m - 2500.0) / 2000.0) * 60.0, 0.0, 60.0)
    corridor_pts = _clamp(((adjacent_max_elev - 2800.0) / 2200.0) * 40.0, 0.0, 40.0)
    raw = round(_clamp(elev_pts + corridor_pts), 2)
    explanation = (
        f"Verified elevation {settlement.elevation_m} m; adjacent corridor max "
        f"{adjacent_max_elev} m."
    )
    return raw, explanation


def _score_connectivity(
    settlement: Settlement,
    connectivity: RoadConnectivityResponse,
    passes_by_code: dict[str, MountainPass],
    roads: list[RoadSegment],
    depots: list[SupplyDepot],
) -> tuple[float, float, list[str], str, list[str]]:
    access = next(
        a for a in connectivity.settlement_access if a.settlement_code == settlement.code
    )
    limitations: list[str] = []
    penalty = 0.0

    # Identify critical road/pass dependencies along path OR blocking adjacent links
    dependencies: list[str] = []
    adj_roads = [
        r for r in roads if r.from_node_code == settlement.code or r.to_node_code == settlement.code
    ]
    for r in adj_roads:
        if r.operational_status == OperationalStatus.CLOSED.value:
            dependencies.append(r.code)
        if r.pass_code and r.pass_code in connectivity.closed_passes:
            dependencies.append(r.pass_code)
    for node in access.shortest_path_nodes:
        if node in passes_by_code and node not in dependencies:
            dependencies.append(node)
        elif (
            node in connectivity.articulation_points
            and node != settlement.code
            and node not in dependencies
        ):
            dependencies.append(node)

    unknown_links = sum(
        1 for r in adj_roads if r.operational_status == OperationalStatus.UNKNOWN.value
    )
    if unknown_links > 0:
        penalty = min(0.15, 0.07 * unknown_links)
        limitations.append(
            f"{unknown_links} adjacent road segment(s) have unverified ('unknown') status."
        )

    if not access.reachable_from_any_depot:
        raw = 100.0
        explanation = "Settlement is currently cut off from all reachable district supply depots."
        return raw, penalty, sorted(set(dependencies)), explanation, limitations

    # Reachable: combine distance to nearest depot (40 pts), single-link fragility (30 pts),
    # pass/cut-vertex dependency (20 pts), and restricted-link penalty (10 pts)
    dist = float(access.distance_to_depot_km or 0.0)
    dist_pts = _clamp((dist / 80.0) * 40.0, 0.0, 40.0)
    fragility_pts = 30.0 if access.degree <= 1 else (15.0 if access.degree == 2 else 5.0)
    pass_dep_pts = 20.0 if any(n in passes_by_code for n in access.shortest_path_nodes) else 5.0
    restricted_adj = any(
        r.operational_status == OperationalStatus.RESTRICTED.value for r in adj_roads
    )
    restricted_pts = 10.0 if restricted_adj else 0.0
    raw = round(_clamp(dist_pts + fragility_pts + pass_dep_pts + restricted_pts), 2)

    depot_note = (
        f"Reachable from {access.nearest_depot_code} ({dist:.1f} km, degree {access.degree})."
        if depots
        else f"Network degree {access.degree}."
    )
    return raw, penalty, sorted(set(dependencies)), depot_note, limitations


def _score_vulnerability(
    demographics: SettlementDemographics | None,
) -> tuple[float, bool, float, str, list[str]]:
    if demographics is None:
        return (
            0.0,
            False,
            0.15,
            "No demographic or vulnerability profile recorded; not fabricated.",
            [
                "Demographic and vulnerability profile missing; record via "
                "PUT /api/v1/resources/settlements/{code}/demographics."
            ],
        )

    vuln_ratio = demographics.vulnerable_total / max(demographics.total_population, 1)
    # Vulnerable ratio (70 pts: 0..50%+ vulnerable) + population exposure scale (30 pts)
    ratio_pts = _clamp((vuln_ratio / 0.50) * 70.0, 0.0, 70.0)
    pop_scale = math.log1p(demographics.total_population) / math.log1p(2500)
    pop_pts = _clamp(pop_scale * 30.0, 0.0, 30.0)
    raw = round(_clamp(ratio_pts + pop_pts), 2)
    explanation = (
        f"{demographics.vulnerable_total}/{demographics.total_population} vulnerable residents "
        f"({vuln_ratio * 100:.1f}%: elderly={demographics.elderly_count}, "
        f"u5={demographics.children_under_5_count}, "
        f"disabilities={demographics.persons_with_disabilities_count}, "
        f"chronic={demographics.chronic_medical_dependent_count})."
    )
    return raw, True, 0.0, explanation, []


def classify_risk_band(score: float) -> str:
    if score >= RISK_BANDS["critical_min"]:
        return "critical"
    if score >= RISK_BANDS["high_min"]:
        return "high"
    if score >= RISK_BANDS["moderate_min"]:
        return "moderate"
    return "low"


def classify_isolation_likelihood(score: float, reachable: bool) -> str:
    if not reachable or score >= 75.0:
        return "imminent"
    if score >= 55.0:
        return "high"
    if score >= 30.0:
        return "moderate"
    return "low"


def evaluate_settlement_isolation(
    *,
    settlement: Settlement,
    connectivity: RoadConnectivityResponse,
    passes_by_code: dict[str, MountainPass],
    roads: list[RoadSegment],
    depots: list[SupplyDepot],
    weather_snapshot: WeatherSnapshot | None,
    demographics: SettlementDemographics | None,
    fresh_minutes: int = 60,
    stale_minutes: int = 360,
    now: datetime | None = None,
) -> SettlementIsolationResponse:
    ts = now or datetime.now(UTC)
    freshness, _ = classify_freshness(
        weather_snapshot.fetched_at if weather_snapshot else None,
        now=ts,
        fresh_minutes=fresh_minutes,
        stale_minutes=stale_minutes,
    )

    w_raw, w_avail, w_pen, w_exp, w_lims = _score_weather(settlement, weather_snapshot, freshness)
    t_raw, t_exp = _score_terrain(settlement, roads)
    c_raw, c_pen, deps, c_exp, c_lims = _score_connectivity(
        settlement, connectivity, passes_by_code, roads, depots
    )
    v_raw, v_avail, v_pen, v_exp, v_lims = _score_vulnerability(demographics)

    factors = [
        FactorContribution(
            factor="weather_severity",
            weight=ISOLATION_WEIGHTS["weather_severity"],
            raw_score_0_100=w_raw,
            weighted_contribution=round(w_raw * ISOLATION_WEIGHTS["weather_severity"], 2),
            data_available=w_avail,
            input_provenance=DataProvenance(weather_snapshot.provenance)
            if weather_snapshot
            else None,
            explanation=w_exp,
        ),
        FactorContribution(
            factor="terrain_exposure",
            weight=ISOLATION_WEIGHTS["terrain_exposure"],
            raw_score_0_100=t_raw,
            weighted_contribution=round(t_raw * ISOLATION_WEIGHTS["terrain_exposure"], 2),
            data_available=True,
            input_provenance=DataProvenance(settlement.provenance),
            explanation=t_exp,
        ),
        FactorContribution(
            factor="road_connectivity",
            weight=ISOLATION_WEIGHTS["road_connectivity"],
            raw_score_0_100=c_raw,
            weighted_contribution=round(c_raw * ISOLATION_WEIGHTS["road_connectivity"], 2),
            data_available=True,
            input_provenance=DataProvenance.ESTIMATED,
            explanation=c_exp,
        ),
        FactorContribution(
            factor="population_vulnerability",
            weight=ISOLATION_WEIGHTS["population_vulnerability"],
            raw_score_0_100=v_raw,
            weighted_contribution=round(v_raw * ISOLATION_WEIGHTS["population_vulnerability"], 2),
            data_available=v_avail,
            input_provenance=DataProvenance(demographics.provenance) if demographics else None,
            explanation=v_exp,
        ),
    ]

    risk_score = round(_clamp(sum(f.weighted_contribution for f in factors)), 2)
    confidence = round(max(0.10, min(1.0, 1.0 - w_pen - c_pen - v_pen)), 2)
    access = next(
        a for a in connectivity.settlement_access if a.settlement_code == settlement.code
    )

    return SettlementIsolationResponse(
        settlement_code=settlement.code,
        settlement_name=settlement.name,
        district_code=settlement.district_code,
        valley=settlement.valley,
        elevation_m=settlement.elevation_m,
        risk_score=risk_score,
        risk_band=classify_risk_band(risk_score),
        isolation_likelihood=classify_isolation_likelihood(
            risk_score, access.reachable_from_any_depot
        ),
        confidence=confidence,
        provenance=DataProvenance.ESTIMATED,
        factor_contributions=factors,
        critical_road_dependencies=deps,
        data_limitations=w_lims + c_lims + v_lims,
        weather_freshness=freshness.value,
        evaluated_at=ts,
    )
