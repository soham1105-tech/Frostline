"""Pure deterministic Survival Resource Engine (burn rates, thermal scaling, shortages)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from frostline.core.provenance import DataProvenance
from frostline.geospatial.models import Settlement
from frostline.isolation.engine import SURVIVAL_BASELINES, SURVIVAL_THRESHOLDS_DAYS
from frostline.resources.models import (
    CATEGORY_CANONICAL_UNITS,
    ResourceCategory,
    SettlementDemographics,
    SettlementInventory,
)
from frostline.resources.schemas import CategorySurvivalAssessment, SettlementSurvivalResponse
from frostline.weather.models import WeatherSnapshot

_STATUS_SEVERITY_ORDER = {
    "critical": 0,
    "warning": 1,
    "watch": 2,
    "adequate": 3,
    "insufficient_data": 4,
}


def classify_shortage_status(days_remaining: float | None) -> str:
    if days_remaining is None:
        return "insufficient_data"
    if days_remaining <= SURVIVAL_THRESHOLDS_DAYS["critical_max"]:
        return "critical"
    if days_remaining <= SURVIVAL_THRESHOLDS_DAYS["warning_max"]:
        return "warning"
    if days_remaining <= SURVIVAL_THRESHOLDS_DAYS["watch_max"]:
        return "watch"
    return "adequate"


def compute_heating_thermal_multiplier(ambient_temp_c: float) -> float:
    """Increase heating fuel burn linearly as ambient temperature drops below 0°C."""
    deg_below_zero = max(0.0, -ambient_temp_c)
    slope = float(SURVIVAL_BASELINES["heating_thermal_slope_per_deg_below_0c"])
    mult = 1.0 + deg_below_zero * slope
    return round(min(mult, float(SURVIVAL_BASELINES["heating_thermal_multiplier_max"])), 3)


def compute_daily_burn_rate(
    *,
    category: ResourceCategory,
    demographics: SettlementDemographics,
    ambient_temp_c: float,
) -> tuple[float, float, str]:
    """Return (daily_burn_rate, thermal_multiplier, transparent_formula_note)."""
    if category == ResourceCategory.FOOD:
        rate = float(SURVIVAL_BASELINES["food_kg_per_person_day"])
        burn = demographics.total_population * rate
        return round(burn, 3), 1.0, f"{demographics.total_population} people × {rate} kg/day"

    if category == ResourceCategory.DRINKING_WATER:
        rate = float(SURVIVAL_BASELINES["drinking_water_liters_per_person_day"])
        burn = demographics.total_population * rate
        return round(burn, 3), 1.0, f"{demographics.total_population} people × {rate} L/day"

    if category == ResourceCategory.HEATING_FUEL:
        base_hh = float(SURVIVAL_BASELINES["heating_fuel_kwh_per_household_day_at_0c"])
        mult = compute_heating_thermal_multiplier(ambient_temp_c)
        burn = demographics.households * base_hh * mult
        return (
            round(burn, 3),
            mult,
            f"{demographics.households} households × {base_hh} kWh/day × "
            f"{mult} thermal factor ({ambient_temp_c:.1f}°C)",
        )

    # Essential medicine patient-days/day scaled by vulnerable cohort & extreme cold stress
    base_pop = demographics.total_population * float(
        SURVIVAL_BASELINES["medicine_base_patient_days_per_person"]
    )
    vuln_load = (
        demographics.chronic_medical_dependent_count
        * float(SURVIVAL_BASELINES["medicine_chronic_weight"])
        + demographics.elderly_count * float(SURVIVAL_BASELINES["medicine_elderly_weight"])
        + demographics.children_under_5_count
        * float(SURVIVAL_BASELINES["medicine_child_u5_weight"])
    )
    cold_mult = (
        float(SURVIVAL_BASELINES["medicine_hypothermia_multiplier"])
        if ambient_temp_c <= float(SURVIVAL_BASELINES["medicine_hypothermia_cold_threshold_c"])
        else 1.0
    )
    burn = max(0.5, (base_pop + vuln_load) * cold_mult)
    return (
        round(burn, 3),
        cold_mult,
        f"({base_pop:.2f} base + {vuln_load:.2f} vulnerable demand) × {cold_mult} cold factor",
    )


def evaluate_settlement_survival(
    *,
    settlement: Settlement,
    demographics: SettlementDemographics | None,
    inventories_by_category: dict[str, SettlementInventory],
    weather_snapshot: WeatherSnapshot | None,
    now: datetime | None = None,
) -> SettlementSurvivalResponse:
    ts = now or datetime.now(UTC)
    missing_inputs: list[str] = []
    limitations: list[str] = []

    if demographics is None:
        missing_inputs.append("demographics")
        limitations.append(
            "Population and household counts missing; consumption cannot be calculated."
        )

    if weather_snapshot is not None:
        ambient_temp = float(weather_snapshot.temperature_c)
        weather_prov = DataProvenance(weather_snapshot.provenance)
    else:
        ambient_temp = 0.0
        weather_prov = None
        missing_inputs.append("weather_snapshot")
        limitations.append(
            "Live weather unavailable; thermal heating multiplier defaulted to 0.0°C reference."
        )

    categories_out: list[CategorySurvivalAssessment] = []
    valid_days: list[float] = []
    computed_statuses: list[str] = []

    for cat in ResourceCategory:
        inv = inventories_by_category.get(cat.value)
        unit = CATEGORY_CANONICAL_UNITS[cat]
        if inv is None:
            missing_inputs.append(f"inventory:{cat.value}")

        freeze_risk = (
            cat == ResourceCategory.DRINKING_WATER
            and weather_snapshot is not None
            and ambient_temp <= float(SURVIVAL_BASELINES["water_freeze_risk_temp_c"])
        )

        if demographics is None or inv is None:
            categories_out.append(
                CategorySurvivalAssessment(
                    category=cat,
                    unit=unit,
                    current_quantity=inv.quantity if inv else None,
                    inventory_provenance=DataProvenance(inv.provenance) if inv else None,
                    inventory_recorded_at=inv.recorded_at if inv else None,
                    daily_burn_rate=None,
                    thermal_multiplier=1.0,
                    days_of_supply_remaining=None,
                    shortage_status="insufficient_data",
                    estimated_critical_at=None,
                    estimated_depletion_at=None,
                    freeze_risk=freeze_risk,
                    formula_note=(
                        "Insufficient verified inputs (requires demographics and inventory)."
                    ),
                )
            )
            continue

        burn, mult, note = compute_daily_burn_rate(
            category=cat, demographics=demographics, ambient_temp_c=ambient_temp
        )
        dosr = round(inv.quantity / max(burn, 1e-6), 2)
        s_status = classify_shortage_status(dosr)
        valid_days.append(dosr)
        computed_statuses.append(s_status)

        crit_days_left = max(0.0, dosr - SURVIVAL_THRESHOLDS_DAYS["critical_max"])
        estimated_critical_at = ts + timedelta(days=crit_days_left)
        estimated_depletion_at = ts + timedelta(days=dosr)

        categories_out.append(
            CategorySurvivalAssessment(
                category=cat,
                unit=unit,
                current_quantity=inv.quantity,
                inventory_provenance=DataProvenance(inv.provenance),
                inventory_recorded_at=inv.recorded_at,
                daily_burn_rate=burn,
                thermal_multiplier=mult,
                days_of_supply_remaining=dosr,
                shortage_status=s_status,
                estimated_critical_at=estimated_critical_at,
                estimated_depletion_at=estimated_depletion_at,
                freeze_risk=freeze_risk,
                formula_note=note,
            )
        )

    if computed_statuses:
        overall = min(computed_statuses, key=lambda s: _STATUS_SEVERITY_ORDER[s])
    else:
        overall = "insufficient_data"

    return SettlementSurvivalResponse(
        settlement_code=settlement.code,
        settlement_name=settlement.name,
        district_code=settlement.district_code,
        overall_status=overall,
        min_days_of_supply=min(valid_days) if valid_days else None,
        ambient_temp_c=float(weather_snapshot.temperature_c) if weather_snapshot else None,
        weather_provenance=weather_prov,
        demographics_provenance=DataProvenance(demographics.provenance) if demographics else None,
        provenance=DataProvenance.ESTIMATED,
        missing_inputs=missing_inputs,
        data_limitations=limitations,
        assumptions=SURVIVAL_BASELINES,
        categories=categories_out,
        evaluated_at=ts,
    )
