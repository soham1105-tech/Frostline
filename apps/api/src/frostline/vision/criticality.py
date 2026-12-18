"""Explainable 0-100 Visual Incident Criticality Engine (provisional decision support)."""

from __future__ import annotations

from frostline.vision.models import PriorityLevel, VisualIncidentCategory
from frostline.vision.schemas import (
    CriticalityAssessment,
    CriticalityFactorScore,
    GeospatialConsequenceAssessment,
    VisionClassificationResult,
)

CRITICALITY_METHODOLOGY_VERSION = "frostline-visual-criticality-v1.0"

CRITICALITY_WEIGHTS: dict[str, float] = {
    "visual_hazard_severity": 0.25,
    "population_exposure": 0.20,
    "road_network_disruption": 0.25,
    "weather_escalation": 0.15,
    "resource_accessibility": 0.15,
}

HAZARD_SEVERITY_PRIORS: dict[VisualIncidentCategory, float] = {
    VisualIncidentCategory.AVALANCHE_DEBRIS: 95.0,
    VisualIncidentCategory.DAMAGED_BRIDGE_INFRASTRUCTURE: 90.0,
    VisualIncidentCategory.FIRE_SMOKE: 88.0,
    VisualIncidentCategory.LANDSLIDE_ROCKFALL: 82.0,
    VisualIncidentCategory.FLOODING: 80.0,
    VisualIncidentCategory.SNOW_BLOCKED_ROAD: 72.0,
    VisualIncidentCategory.DAMAGED_WATER_INFRASTRUCTURE: 70.0,
    VisualIncidentCategory.OTHER_UNKNOWN: 30.0,
}

PRIORITY_LABELS: dict[PriorityLevel, str] = {
    PriorityLevel.P0: "P0 — Life-Threatening (Provisional)",
    PriorityLevel.P1: "P1 — Critical (Provisional)",
    PriorityLevel.P2: "P2 — Urgent (Provisional)",
    PriorityLevel.P3: "P3 — Routine (Provisional)",
}


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def compute_incident_criticality(
    *,
    classification: VisionClassificationResult,
    geospatial: GeospatialConsequenceAssessment,
    citizen_category: VisualIncidentCategory | None = None,
    gps_accuracy_m: float | None = None,
) -> CriticalityAssessment:
    """Compute transparent 0-100 provisional incident criticality with confidence accounting."""
    missing_inputs = list(geospatial.missing_inputs)
    assumptions = [
        "Provisional decision-support triage only; NOT clinically or emergency-service validated.",
        "Road disruption assumes hypothetical closure of nearest corridor until field verified.",
        "AI classification never auto-verifies an incident or authorizes emergency dispatch.",
    ]
    confidence_penalty = 0.0

    # 1. Visual Hazard Severity (25%)
    if not classification.abstained and classification.confidence > 0:
        prior = HAZARD_SEVERITY_PRIORS[classification.predicted_category]
        visual_raw = round(_clamp(prior * (0.55 + 0.45 * classification.confidence)), 2)
        visual_available = True
        visual_exp = (
            f"AI classified '{classification.predicted_category.value}' "
            f"(confidence {classification.confidence:.0%}, prior {prior:.0f}/100)."
        )
        if classification.confidence < 0.75:
            confidence_penalty += 0.08
    elif citizen_category is not None and citizen_category != VisualIncidentCategory.OTHER_UNKNOWN:
        # AI abstained or unconfigured: rely cautiously on unverified citizen tag with strict cap
        prior = HAZARD_SEVERITY_PRIORS[citizen_category]
        visual_raw = round(_clamp(prior * 0.45), 2)
        visual_available = False
        confidence_penalty += 0.22
        missing_inputs.append("validated_ai_visual_classification")
        visual_exp = (
            f"AI {classification.inference_status.value}; cautiously weighted unverified citizen "
            f"category '{citizen_category.value}' at 45% cap pending human photo review."
        )
    else:
        visual_raw = 0.0
        visual_available = False
        confidence_penalty += 0.25
        missing_inputs.append("validated_ai_visual_classification")
        visual_exp = (
            f"AI {classification.inference_status.value} with no specific citizen category; "
            "visual severity not fabricated."
        )

    # 2. Population Exposure (20%)
    if geospatial.total_verified_population_exposed is not None:
        pop = geospatial.total_verified_population_exposed
        vuln = geospatial.total_verified_vulnerable_exposed or 0
        pop_pts = _clamp((pop / 1000.0) * 60.0, 0.0, 60.0)
        vuln_pts = _clamp((vuln / 200.0) * 40.0, 0.0, 40.0)
        pop_raw = round(_clamp(pop_pts + vuln_pts), 2)
        pop_available = True
        pop_exp = (
            f"{pop} verified residents ({vuln} vulnerable) across "
            f"{len(geospatial.affected_settlements)} potentially affected settlement(s)."
        )
    else:
        pop_raw = 0.0
        pop_available = False
        confidence_penalty += 0.20
        missing_inputs.append("verified_settlement_demographics")
        pop_exp = (
            "Verified population demographics unavailable for affected settlements; "
            "exposure scored 0 rather than fabricated."
        )

    # 3. Road-Network Disruption (25%)
    if geospatial.within_road_corridor and geospatial.nearest_road_segment_code:
        isolated_count = len(geospatial.newly_isolated_settlements)
        detour_count = sum(
            1 for s in geospatial.affected_settlements if s.impact_type == "detour_increased"
        )
        road_pts = 20.0  # on primary Himalayan road corridor
        if geospatial.is_bridge_corridor:
            road_pts += 30.0
        if geospatial.alternative_route_available is False:
            road_pts += 25.0
        road_pts += min(25.0, isolated_count * 12.5 + detour_count * 6.0)
        road_raw = round(_clamp(road_pts), 2)
        road_available = True
        road_exp = (
            f"Matched {geospatial.nearest_road_segment_name} "
            f"({geospatial.distance_to_road_m:.0f}m): "
            f"bridge_corridor={geospatial.is_bridge_corridor}, "
            f"alt_route={geospatial.alternative_route_available}, "
            f"newly_isolated={isolated_count}."
        )
    else:
        road_raw = 10.0 if geospatial.nearest_settlement_code else 0.0
        road_available = False
        confidence_penalty += 0.15
        road_exp = "Location >5 km from mapped primary road network; road disruption uncertain."

    # 4. Weather Escalation (15%)
    wx = geospatial.weather_context
    freshness = str(wx.get("freshness_status", "unavailable"))
    if freshness != "unavailable" and wx.get("temperature_c") is not None:
        snow_24 = float(wx.get("next_24h_snowfall_cm") or 0.0)
        min_temp = float(
            wx.get("next_24h_min_temp_c")
            if wx.get("next_24h_min_temp_c") is not None
            else wx.get("temperature_c", 0.0)
        )
        gusts = float(wx.get("wind_gusts_kmh") or 0.0)
        wx_raw = round(
            _clamp(
                _clamp((snow_24 / 25.0) * 45.0, 0.0, 45.0)
                + _clamp((max(0.0, -min_temp) / 20.0) * 35.0, 0.0, 35.0)
                + _clamp((gusts / 65.0) * 20.0, 0.0, 20.0)
            ),
            2,
        )
        wx_available = True
        if freshness == "stale":
            confidence_penalty += 0.06
        elif freshness == "expired":
            confidence_penalty += 0.12
        wx_exp = (
            f"Open-Meteo forecast ({freshness}): 24h snow {snow_24:.1f} cm, "
            f"min temp {min_temp:.1f}°C, gusts {gusts:.1f} km/h."
        )
    else:
        wx_raw = 0.0
        wx_available = False
        confidence_penalty += 0.15
        wx_exp = "No Open-Meteo weather forecast synced for nearest settlement; weather scored 0."

    # 5. Resource Accessibility (15%)
    supply_days = [
        s.min_days_of_supply
        for s in geospatial.affected_settlements
        if s.min_days_of_supply is not None
    ]
    if supply_days:
        min_days = min(supply_days)
        stock_pts = _clamp(((14.0 - min_days) / 14.0) * 65.0, 0.0, 65.0)
        depot_pts = 35.0 if geospatial.newly_isolated_settlements else (
            min(35.0, (geospatial.nearest_depot_distance_km or 0.0) * 0.5)
        )
        res_raw = round(_clamp(stock_pts + depot_pts), 2)
        res_available = True
        res_exp = (
            f"Minimum verified supply runway {min_days:.1f}d; nearest depot "
            f"{geospatial.nearest_reachable_depot_name or 'unreachable'} "
            f"({geospatial.nearest_depot_distance_km} km)."
        )
    elif geospatial.nearest_depot_distance_km is not None or geospatial.newly_isolated_settlements:
        res_raw = round(
            _clamp(
                45.0 if geospatial.newly_isolated_settlements
                else min(35.0, (geospatial.nearest_depot_distance_km or 0.0) * 0.5)
            ),
            2,
        )
        res_available = False
        confidence_penalty += 0.12
        res_exp = (
            "Village survival inventories not recorded; scored solely on depot road distance/loss."
        )
    else:
        res_raw = 0.0
        res_available = False
        confidence_penalty += 0.15
        res_exp = "No depot reachability or inventory records available."

    # GPS accuracy uncertainty penalty
    if gps_accuracy_m is None:
        confidence_penalty += 0.05
    elif gps_accuracy_m > 250.0:
        confidence_penalty += 0.12

    factors = [
        CriticalityFactorScore(
            factor="visual_hazard_severity",
            weight=CRITICALITY_WEIGHTS["visual_hazard_severity"],
            raw_score=visual_raw,
            weighted_contribution=round(
                visual_raw * CRITICALITY_WEIGHTS["visual_hazard_severity"], 2
            ),
            data_available=visual_available,
            explanation=visual_exp,
        ),
        CriticalityFactorScore(
            factor="population_exposure",
            weight=CRITICALITY_WEIGHTS["population_exposure"],
            raw_score=pop_raw,
            weighted_contribution=round(pop_raw * CRITICALITY_WEIGHTS["population_exposure"], 2),
            data_available=pop_available,
            explanation=pop_exp,
        ),
        CriticalityFactorScore(
            factor="road_network_disruption",
            weight=CRITICALITY_WEIGHTS["road_network_disruption"],
            raw_score=road_raw,
            weighted_contribution=round(
                road_raw * CRITICALITY_WEIGHTS["road_network_disruption"], 2
            ),
            data_available=road_available,
            explanation=road_exp,
        ),
        CriticalityFactorScore(
            factor="weather_escalation",
            weight=CRITICALITY_WEIGHTS["weather_escalation"],
            raw_score=wx_raw,
            weighted_contribution=round(wx_raw * CRITICALITY_WEIGHTS["weather_escalation"], 2),
            data_available=wx_available,
            explanation=wx_exp,
        ),
        CriticalityFactorScore(
            factor="resource_accessibility",
            weight=CRITICALITY_WEIGHTS["resource_accessibility"],
            raw_score=res_raw,
            weighted_contribution=round(
                res_raw * CRITICALITY_WEIGHTS["resource_accessibility"], 2
            ),
            data_available=res_available,
            explanation=res_exp,
        ),
    ]

    total_score = round(_clamp(sum(f.weighted_contribution for f in factors)), 2)
    confidence = round(max(0.05, min(1.0, 1.0 - confidence_penalty)), 2)
    available_count = sum(1 for f in factors if f.data_available)
    insufficient_data = confidence < 0.35 or available_count < 2

    if total_score >= 75.0:
        priority = PriorityLevel.P0
    elif total_score >= 55.0:
        priority = PriorityLevel.P1
    elif total_score >= 30.0:
        priority = PriorityLevel.P2
    else:
        priority = PriorityLevel.P3

    return CriticalityAssessment(
        methodology_version=CRITICALITY_METHODOLOGY_VERSION,
        score=total_score,
        priority_level=priority,
        priority_label=PRIORITY_LABELS[priority],
        confidence=confidence,
        insufficient_data=insufficient_data,
        provisional_decision_support=True,
        clinically_validated=False,
        advisory_notice=(
            "Provisional triage score for human responder review only. Not clinically or "
            "emergency-service validated; human verification is mandatory before dispatch."
        ),
        factors=factors,
        missing_inputs=sorted(set(missing_inputs)),
        assumptions=assumptions,
    )
