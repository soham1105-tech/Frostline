"""Deterministic incident classification, severity scoring, and unified P0-P3 prioritisation."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.community.models import CommunityReport, VerificationStatus
from frostline.core.provenance import DataProvenance
from frostline.geospatial.graph import analyze_district_connectivity
from frostline.geospatial.models import MountainPass, RoadSegment, Settlement, SupplyDepot
from frostline.intelligence.schemas import (
    IntelligenceFactor,
    PrioritisedEmergencyItem,
    PrioritisedEmergencyQueueResponse,
)
from frostline.resources.models import SettlementDemographics
from frostline.resources.schemas import SettlementSurvivalResponse
from frostline.vision.models import VisualIncidentCluster
from frostline.weather.models import WeatherSnapshot

PRIORITISATION_METHODOLOGY_VERSION = "frostline-emergency-prioritisation-v1.0"

PRIORITISATION_WEIGHTS: dict[str, float] = {
    "hazard_severity": 0.30,
    "geospatial_disruption": 0.25,
    "verification_corroboration": 0.15,
    "population_vulnerability": 0.15,
    "urgency_recency_weather": 0.15,
}

PRIORITISATION_ADVISORY = (
    "Deterministic emergency triage ranking for human incident commanders and field responders. "
    "Unverified reports are never treated as confirmed incidents; human approval is mandatory "
    "before dispatching emergency resources."
)

_LIFE_SAFETY_RE = re.compile(
    r"\b(trapped|buried|hypothermia|oxygen|cardiac|pregnant|bleeding|sos|rescue|"
    r"stranded|unconscious|medical emergency|frostbite)\b",
    re.IGNORECASE,
)
_AVALANCHE_RE = re.compile(
    r"\b(avalanche|snowslide|landslide|rockfall|boulder|mudslide|glacier)\b",
    re.IGNORECASE,
)
_INFRA_RE = re.compile(
    r"\b(bridge|culvert|washed away|collapsed|power outage|substation|water pipe|burst)\b",
    re.IGNORECASE,
)

_REPORT_CATEGORY_BASE: dict[str, tuple[str, float]] = {
    "emergency_assistance": ("life_safety_rescue", 90.0),
    "infrastructure_damage": ("infrastructure_failure", 78.0),
    "blocked_road": ("corridor_blockage", 72.0),
    "medicine_shortage": ("survival_shortage", 82.0),
    "fuel_shortage": ("survival_shortage", 76.0),
    "water_shortage": ("survival_shortage", 74.0),
    "food_shortage": ("survival_shortage", 70.0),
    "snowfall_hazard": ("severe_weather_hazard", 66.0),
}

_VISUAL_CATEGORY_BASE: dict[str, tuple[str, float]] = {
    "avalanche_debris": ("avalanche_slide", 94.0),
    "damaged_bridge_infrastructure": ("infrastructure_failure", 90.0),
    "fire_smoke": ("life_safety_rescue", 88.0),
    "landslide_rockfall": ("avalanche_slide", 84.0),
    "flooding": ("life_safety_rescue", 82.0),
    "snow_blocked_road": ("corridor_blockage", 74.0),
    "damaged_water_infrastructure": ("infrastructure_failure", 72.0),
    "other_unknown": ("severe_weather_hazard", 38.0),
}

_SEVERITY_MULTIPLIER = {
    "critical": 1.0,
    "high": 0.85,
    "medium": 0.65,
    "low": 0.45,
}


def _clamp(val: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, val))


def classify_text_incident(
    raw_category: str,
    title: str,
    description: str,
    reported_severity: str,
) -> tuple[str, float, str]:
    """Deterministic rule-based incident classifier + severity scorer (zero LLM dependency)."""
    unified, base_prior = _REPORT_CATEGORY_BASE.get(raw_category, ("severe_weather_hazard", 50.0))
    combined = f"{title} {description}"
    boost = 0.0
    notes: list[str] = [f"Category '{raw_category}' baseline {base_prior:.0f}/100"]

    if _LIFE_SAFETY_RE.search(combined):
        unified = "life_safety_rescue"
        boost += 16.0
        notes.append("life-safety keyword detected (+16)")
    elif _AVALANCHE_RE.search(combined):
        unified = "avalanche_slide"
        boost += 12.0
        notes.append("avalanche/slide hazard indicator (+12)")
    elif _INFRA_RE.search(combined) and unified != "life_safety_rescue":
        unified = "infrastructure_failure"
        boost += 8.0
        notes.append("critical infrastructure keyword (+8)")

    mult = _SEVERITY_MULTIPLIER.get(reported_severity, 0.7)
    score = round(_clamp(base_prior * mult + boost), 2)
    notes.append(f"reported severity '{reported_severity}' ({mult:.2f}x)")
    return unified, score, "; ".join(notes)


def _score_verification(
    verification_status: str, corroboration_count: int
) -> tuple[float, float, str]:
    """Return (raw_0_100, confidence_penalty, explanation)."""
    if verification_status == VerificationStatus.RESPONDER_VERIFIED.value:
        return 100.0, 0.0, "Responder-verified incident (highest evidentiary weight)."
    if verification_status == VerificationStatus.COMMUNITY_CORROBORATED.value:
        pts = min(85.0, 62.0 + corroboration_count * 8.0)
        return (
            pts,
            0.10,
            f"Community-corroborated ({corroboration_count} independent confirmation(s)).",
        )
    return (
        30.0,
        0.22,
        "Unverified submission — surfaced for human triage; not treated as confirmed incident.",
    )


def _score_population_exposure(
    settlement: Settlement | None,
    demo: SettlementDemographics | None,
) -> tuple[float, int | None, str, bool, float, str]:
    """Return (raw_0_100, exposed_pop, basis, available, conf_penalty, explanation)."""
    if demo is not None:
        pop = demo.total_population
        vuln = demo.vulnerable_total
        raw = round(
            _clamp(
                _clamp((pop / 1000.0) * 55.0, 0.0, 55.0) + _clamp((vuln / 180.0) * 45.0, 0.0, 45.0)
            ),
            2,
        )
        return (
            raw,
            pop,
            "verified_demographics",
            True,
            0.0,
            f"Verified settlement demographics: {pop} residents ({vuln} vulnerable).",
        )
    if settlement is not None and settlement.population_census_2011 is not None:
        pop = int(settlement.population_census_2011)
        raw = round(_clamp((pop / 1200.0) * 55.0, 10.0, 55.0), 2)
        return (
            raw,
            pop,
            "census_2011_fallback",
            True,
            0.12,
            f"Estimated via Census of India 2011 ({pop} residents; vulnerability unrecorded).",
        )
    return (
        0.0,
        None,
        "unavailable",
        False,
        0.18,
        "Settlement population exposure unavailable; scored 0 rather than fabricated.",
    )


def _score_urgency_weather(
    created_at: datetime,
    now: datetime,
    wx: WeatherSnapshot | None,
    survival: SettlementSurvivalResponse | None,
) -> tuple[float, bool, str]:
    age_hours = max(0.0, (now - created_at).total_seconds() / 3600.0)
    recency_pts = _clamp(45.0 * (1.0 - min(age_hours, 48.0) / 48.0), 5.0, 45.0)

    wx_pts = 0.0
    wx_note = "no weather feed"
    if wx is not None:
        snow = float(wx.next_24h_snowfall_cm or 0.0)
        min_t = float(
            wx.next_24h_min_temp_c if wx.next_24h_min_temp_c is not None else wx.temperature_c
        )
        wx_pts = _clamp((snow / 25.0) * 18.0 + (max(0.0, -min_t) / 20.0) * 12.0, 0.0, 30.0)
        wx_note = f"24h snow {snow:.1f} cm, min {min_t:.1f}°C"

    supply_pts = 0.0
    supply_note = "stock unrecorded"
    if survival is not None and survival.min_days_of_supply is not None:
        dosr = survival.min_days_of_supply
        supply_pts = _clamp(((10.0 - dosr) / 10.0) * 25.0, 0.0, 25.0)
        supply_note = f"min supply {dosr:.1f}d"

    total = round(_clamp(recency_pts + wx_pts + supply_pts), 2)
    return (
        total,
        wx is not None or (survival is not None and survival.min_days_of_supply is not None),
        f"Age {age_hours:.1f}h ({recency_pts:.0f} pts), "
        f"weather ({wx_note}), survival ({supply_note}).",
    )


def _priority_tier(score: float) -> str:
    if score >= 75.0:
        return "P0"
    if score >= 55.0:
        return "P1"
    if score >= 32.0:
        return "P2"
    return "P3"


def _recommended_action(unified: str, verification_status: str, is_bridge: bool) -> str:
    if verification_status == VerificationStatus.UNVERIFIED.value:
        prefix = "Dispatch field scout / verify via local Panchayat before committing convoy: "
    else:
        prefix = "Commander review & approval required: "
    if unified == "life_safety_rescue":
        return prefix + "prioritize immediate rescue/medical evacuation readiness."
    if unified == "avalanche_slide":
        return prefix + "halt corridor traffic, alert BRO clearance team, assess detour."
    if unified == "corridor_blockage":
        return prefix + (
            "critical bridge bottleneck — prioritize snow/debris clearance & staging."
            if is_bridge
            else "verify road closure and activate detour route."
        )
    if unified == "infrastructure_failure":
        return prefix + "inspect structural safety and evaluate alternate lifeline."
    if unified == "survival_shortage":
        return prefix + "review depot staging allocation for affected settlement."
    return prefix + "monitor Open-Meteo escalation and pre-position winter kit."


async def _postgis_nearest_road_and_settlement(
    session: AsyncSession,
    *,
    district_code: str,
    latitude: float,
    longitude: float,
) -> tuple[str | None, float | None, str | None]:
    params = {"district": district_code, "lon": longitude, "lat": latitude}
    road_row = (
        await session.execute(
            text(
                "SELECT code, ST_Distance(geom::geography, "
                "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) AS dist_m "
                "FROM road_segments WHERE district_code = :district "
                "ORDER BY dist_m ASC LIMIT 1"
            ),
            params,
        )
    ).first()
    settlement_row = (
        await session.execute(
            text(
                "SELECT code FROM settlements WHERE district_code = :district "
                "ORDER BY ST_Distance(geom::geography, "
                "ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography) ASC LIMIT 1"
            ),
            params,
        )
    ).first()
    return (
        str(road_row[0]) if road_row else None,
        round(float(road_row[1]), 1) if road_row else None,
        str(settlement_row[0]) if settlement_row else None,
    )


async def compute_prioritised_emergency_queue(
    session: AsyncSession,
    *,
    district_code: str,
    settlements: list[Settlement],
    passes: list[MountainPass],
    road_segments: list[RoadSegment],
    depots: list[SupplyDepot],
    demographics_by_code: dict[str, SettlementDemographics],
    weather_by_code: dict[str, WeatherSnapshot],
    survival_by_code: dict[str, SettlementSurvivalResponse],
    window_hours: int = 168,
    now: datetime | None = None,
) -> PrioritisedEmergencyQueueResponse:
    """Rank all active community reports and visual incident clusters deterministically (P0-P3)."""
    ts = now or datetime.now(UTC)
    since = ts - timedelta(hours=window_hours)

    connectivity = analyze_district_connectivity(
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=road_segments,
        depots=depots,
    )
    bridge_set = set(connectivity.bridge_segments)
    settlement_by_code = {s.code: s for s in settlements}

    reports = (
        (
            await session.execute(
                select(CommunityReport)
                .where(
                    CommunityReport.district_code == district_code,
                    CommunityReport.verification_status != VerificationStatus.REJECTED.value,
                    CommunityReport.created_at >= since,
                )
                .order_by(CommunityReport.created_at.desc())
                .limit(100)
            )
        )
        .scalars()
        .all()
    )

    clusters = (
        (
            await session.execute(
                select(VisualIncidentCluster)
                .where(
                    VisualIncidentCluster.district_code == district_code,
                    VisualIncidentCluster.verification_status != VerificationStatus.REJECTED.value,
                    VisualIncidentCluster.created_at >= since,
                )
                .order_by(VisualIncidentCluster.created_at.desc())
                .limit(100)
            )
        )
        .scalars()
        .all()
    )

    items: list[PrioritisedEmergencyItem] = []

    # 1. Score Community Reports
    for rep in reports:
        road_code, road_dist_m, nearest_s_code = await _postgis_nearest_road_and_settlement(
            session,
            district_code=district_code,
            latitude=rep.latitude,
            longitude=rep.longitude,
        )
        s_code = rep.settlement_code or nearest_s_code
        settlement = settlement_by_code.get(s_code) if s_code else None
        demo = demographics_by_code.get(s_code) if s_code else None
        wx = weather_by_code.get(s_code) if s_code else None
        surv = survival_by_code.get(s_code) if s_code else None

        unified, haz_score, haz_exp = classify_text_incident(
            rep.category, rep.title, rep.description, rep.severity
        )
        ver_score, ver_pen, ver_exp = _score_verification(
            rep.verification_status, rep.confirm_count
        )
        is_bridge = bool(
            road_code and road_code in bridge_set and (road_dist_m or 99999.0) <= 5000.0
        )
        within_corridor = road_code is not None and (road_dist_m or 99999.0) <= 5000.0
        geo_raw = round(
            _clamp(
                (45.0 if is_bridge else 25.0 if within_corridor else 10.0)
                + (
                    35.0
                    if unified in {"corridor_blockage", "avalanche_slide", "infrastructure_failure"}
                    and within_corridor
                    else 15.0
                )
                + (20.0 if s_code in connectivity.isolated_settlements else 0.0)
            ),
            2,
        )
        geo_exp = (
            f"Matched road {road_code} ({road_dist_m} m; bridge={is_bridge})."
            if within_corridor
            else (
                f"Location >5 km from mapped primary roads "
                f"(nearest settlement {s_code or 'unknown'})."
            )
        )

        pop_raw, exp_pop, exp_basis, pop_avail, pop_pen, pop_exp = _score_population_exposure(
            settlement, demo
        )
        urg_raw, urg_avail, urg_exp = _score_urgency_weather(rep.created_at, ts, wx, surv)

        factors = [
            IntelligenceFactor(
                factor="hazard_severity",
                weight=PRIORITISATION_WEIGHTS["hazard_severity"],
                raw_score_0_100=haz_score,
                weighted_contribution=round(
                    haz_score * PRIORITISATION_WEIGHTS["hazard_severity"], 2
                ),
                data_available=True,
                explanation=haz_exp,
            ),
            IntelligenceFactor(
                factor="geospatial_disruption",
                weight=PRIORITISATION_WEIGHTS["geospatial_disruption"],
                raw_score_0_100=geo_raw,
                weighted_contribution=round(
                    geo_raw * PRIORITISATION_WEIGHTS["geospatial_disruption"], 2
                ),
                data_available=within_corridor or settlement is not None,
                explanation=geo_exp,
            ),
            IntelligenceFactor(
                factor="verification_corroboration",
                weight=PRIORITISATION_WEIGHTS["verification_corroboration"],
                raw_score_0_100=ver_score,
                weighted_contribution=round(
                    ver_score * PRIORITISATION_WEIGHTS["verification_corroboration"], 2
                ),
                data_available=True,
                explanation=ver_exp,
            ),
            IntelligenceFactor(
                factor="population_vulnerability",
                weight=PRIORITISATION_WEIGHTS["population_vulnerability"],
                raw_score_0_100=pop_raw,
                weighted_contribution=round(
                    pop_raw * PRIORITISATION_WEIGHTS["population_vulnerability"], 2
                ),
                data_available=pop_avail,
                explanation=pop_exp,
            ),
            IntelligenceFactor(
                factor="urgency_recency_weather",
                weight=PRIORITISATION_WEIGHTS["urgency_recency_weather"],
                raw_score_0_100=urg_raw,
                weighted_contribution=round(
                    urg_raw * PRIORITISATION_WEIGHTS["urgency_recency_weather"], 2
                ),
                data_available=urg_avail,
                explanation=urg_exp,
            ),
        ]

        total = round(_clamp(sum(f.weighted_contribution for f in factors)), 2)
        confidence = round(max(0.20, min(1.0, 1.0 - ver_pen - pop_pen)), 2)
        limitations: list[str] = []
        if rep.verification_status == VerificationStatus.UNVERIFIED.value:
            limitations.append("Unverified citizen report; field confirmation required.")
        if exp_basis == "census_2011_fallback":
            limitations.append("Population exposure uses Census 2011 fallback.")
        elif exp_basis == "unavailable":
            limitations.append("Population demographics unavailable.")

        items.append(
            PrioritisedEmergencyItem(
                rank=0,
                source_type="community_report",
                source_id=rep.id,
                district_code=district_code,
                title=rep.title,
                raw_category=rep.category,
                unified_hazard_class=unified,  # type: ignore[arg-type]
                verification_status=rep.verification_status,
                provenance=DataProvenance(rep.provenance),
                priority_score=total,
                priority_tier=_priority_tier(total),  # type: ignore[arg-type]
                confidence=confidence,
                latitude=rep.latitude,
                longitude=rep.longitude,
                nearest_settlement_code=s_code,
                nearest_settlement_name=settlement.name if settlement else None,
                nearest_road_segment_code=road_code if within_corridor else None,
                corridor_is_bridge=is_bridge,
                estimated_exposed_population=exp_pop,
                exposure_basis=exp_basis,  # type: ignore[arg-type]
                corroboration_count=rep.confirm_count,
                created_at=rep.created_at,
                factors=factors,
                recommended_action=_recommended_action(unified, rep.verification_status, is_bridge),
                requires_human_approval=True,
                data_limitations=limitations,
            )
        )

    # 2. Score Visual Incident Clusters
    for cl in clusters:
        road_code, road_dist_m, nearest_s_code = await _postgis_nearest_road_and_settlement(
            session,
            district_code=district_code,
            latitude=cl.centroid_lat,
            longitude=cl.centroid_lon,
        )
        s_code = cl.affected_settlement_codes[0] if cl.affected_settlement_codes else nearest_s_code
        settlement = settlement_by_code.get(s_code) if s_code else None
        demo = demographics_by_code.get(s_code) if s_code else None
        wx = weather_by_code.get(s_code) if s_code else None
        surv = survival_by_code.get(s_code) if s_code else None

        unified, base_prior = _VISUAL_CATEGORY_BASE.get(
            cl.primary_category, ("severe_weather_hazard", 45.0)
        )
        haz_score = round(_clamp(max(base_prior * 0.85, float(cl.max_criticality_score))), 2)
        haz_exp = (
            f"Visual cluster '{cl.primary_category}' (prior {base_prior:.0f}, "
            f"max visual criticality {cl.max_criticality_score:.1f}/100)."
        )
        ver_score, ver_pen, ver_exp = _score_verification(
            cl.verification_status, cl.independent_corroboration_count
        )
        effective_road = cl.nearest_road_segment_code or road_code
        is_bridge = bool(effective_road and effective_road in bridge_set)
        affected_count = len(cl.affected_settlement_codes or [])
        geo_raw = round(
            _clamp(
                (45.0 if is_bridge else 25.0 if effective_road else 10.0)
                + min(45.0, affected_count * 15.0)
                + (15.0 if s_code in connectivity.isolated_settlements else 0.0)
            ),
            2,
        )
        geo_exp = (
            f"Visual cluster matched corridor {effective_road} (bridge={is_bridge}, "
            f"{affected_count} affected settlement(s))."
        )
        pop_raw, exp_pop, exp_basis, pop_avail, pop_pen, pop_exp = _score_population_exposure(
            settlement, demo
        )
        urg_raw, urg_avail, urg_exp = _score_urgency_weather(cl.created_at, ts, wx, surv)

        factors = [
            IntelligenceFactor(
                factor="hazard_severity",
                weight=PRIORITISATION_WEIGHTS["hazard_severity"],
                raw_score_0_100=haz_score,
                weighted_contribution=round(
                    haz_score * PRIORITISATION_WEIGHTS["hazard_severity"], 2
                ),
                data_available=True,
                explanation=haz_exp,
            ),
            IntelligenceFactor(
                factor="geospatial_disruption",
                weight=PRIORITISATION_WEIGHTS["geospatial_disruption"],
                raw_score_0_100=geo_raw,
                weighted_contribution=round(
                    geo_raw * PRIORITISATION_WEIGHTS["geospatial_disruption"], 2
                ),
                data_available=effective_road is not None,
                explanation=geo_exp,
            ),
            IntelligenceFactor(
                factor="verification_corroboration",
                weight=PRIORITISATION_WEIGHTS["verification_corroboration"],
                raw_score_0_100=ver_score,
                weighted_contribution=round(
                    ver_score * PRIORITISATION_WEIGHTS["verification_corroboration"], 2
                ),
                data_available=True,
                explanation=ver_exp,
            ),
            IntelligenceFactor(
                factor="population_vulnerability",
                weight=PRIORITISATION_WEIGHTS["population_vulnerability"],
                raw_score_0_100=pop_raw,
                weighted_contribution=round(
                    pop_raw * PRIORITISATION_WEIGHTS["population_vulnerability"], 2
                ),
                data_available=pop_avail,
                explanation=pop_exp,
            ),
            IntelligenceFactor(
                factor="urgency_recency_weather",
                weight=PRIORITISATION_WEIGHTS["urgency_recency_weather"],
                raw_score_0_100=urg_raw,
                weighted_contribution=round(
                    urg_raw * PRIORITISATION_WEIGHTS["urgency_recency_weather"], 2
                ),
                data_available=urg_avail,
                explanation=urg_exp,
            ),
        ]

        total = round(_clamp(sum(f.weighted_contribution for f in factors)), 2)
        confidence = round(max(0.20, min(1.0, 1.0 - ver_pen - pop_pen)), 2)
        limitations = []
        if cl.verification_status == VerificationStatus.UNVERIFIED.value:
            limitations.append("Unverified visual cluster; human photo inspection required.")
        if exp_basis == "census_2011_fallback":
            limitations.append("Population exposure uses Census 2011 fallback.")

        items.append(
            PrioritisedEmergencyItem(
                rank=0,
                source_type="visual_cluster",
                source_id=cl.id,
                district_code=district_code,
                title=f"Visual Cluster: {cl.primary_category.replace('_', ' ').title()}",
                raw_category=cl.primary_category,
                unified_hazard_class=unified,  # type: ignore[arg-type]
                verification_status=cl.verification_status,
                provenance=DataProvenance(cl.provenance),
                priority_score=total,
                priority_tier=_priority_tier(total),  # type: ignore[arg-type]
                confidence=confidence,
                latitude=cl.centroid_lat,
                longitude=cl.centroid_lon,
                nearest_settlement_code=s_code,
                nearest_settlement_name=settlement.name if settlement else None,
                nearest_road_segment_code=effective_road,
                corridor_is_bridge=is_bridge,
                estimated_exposed_population=exp_pop,
                exposure_basis=exp_basis,  # type: ignore[arg-type]
                corroboration_count=cl.independent_corroboration_count,
                created_at=cl.created_at,
                factors=factors,
                recommended_action=_recommended_action(unified, cl.verification_status, is_bridge),
                requires_human_approval=True,
                data_limitations=limitations,
            )
        )

    items.sort(key=lambda i: (-i.priority_score, -i.corroboration_count, i.created_at))
    for idx, item in enumerate(items, start=1):
        item.rank = idx

    return PrioritisedEmergencyQueueResponse(
        district_code=district_code,
        methodology_version=PRIORITISATION_METHODOLOGY_VERSION,
        evaluated_at=ts,
        weights=PRIORITISATION_WEIGHTS,
        total_incidents=len(items),
        p0_count=sum(1 for i in items if i.priority_tier == "P0"),
        p1_count=sum(1 for i in items if i.priority_tier == "P1"),
        p2_count=sum(1 for i in items if i.priority_tier == "P2"),
        p3_count=sum(1 for i in items if i.priority_tier == "P3"),
        requires_human_approval=True,
        advisory_notice=PRIORITISATION_ADVISORY,
        items=items,
    )
