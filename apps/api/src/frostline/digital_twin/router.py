"""Winter Digital Twin scenario creation, listing, and multi-scenario comparison routes."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, require_roles
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session
from frostline.digital_twin.engine import run_winter_digital_twin
from frostline.digital_twin.models import SimulationRun
from frostline.digital_twin.schemas import (
    ScenarioComparisonResponse,
    ScenarioComparisonSummary,
    SettlementSimulationResult,
    SimulationRunResponse,
    SimulationScenarioRequest,
)
from frostline.geospatial.models import MountainPass, RoadSegment, Settlement, SupplyDepot
from frostline.resources.models import SettlementDemographics, SettlementInventory
from frostline.weather.service import get_latest_snapshot_map

router = APIRouter(prefix="/twin", tags=["digital_twin"])


def _to_run_response(run: SimulationRun) -> SimulationRunResponse:
    return SimulationRunResponse(
        id=run.id,
        district_code=run.district_code,
        name=run.name,
        description=run.description,
        scenario_hash=run.scenario_hash,
        provenance="synthetic",
        is_simulated=True,
        parameters=run.parameters,
        baseline_summary=run.baseline_summary,
        scenario_summary=run.scenario_summary,
        diff_summary=run.diff_summary,
        settlement_results=[
            SettlementSimulationResult(**item) for item in run.settlement_results
        ],
        created_at=run.created_at,
    )


@router.post(
    "/scenarios",
    response_model=SimulationRunResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_and_run_scenario(
    body: SimulationScenarioRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> SimulationRunResponse:
    district = await session.get(District, body.district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{body.district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, district.code)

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
                select(MountainPass).where(MountainPass.district_code == district.code)
            )
        )
        .scalars()
        .all()
    )
    roads = list(
        (
            await session.execute(
                select(RoadSegment).where(RoadSegment.district_code == district.code)
            )
        )
        .scalars()
        .all()
    )
    depots = list(
        (
            await session.execute(
                select(SupplyDepot).where(SupplyDepot.district_code == district.code)
            )
        )
        .scalars()
        .all()
    )

    valid_pass_codes = {p.code for p in passes}
    invalid_passes = [c for c in body.closed_pass_codes if c not in valid_pass_codes]
    if invalid_passes:
        raise AppError(
            code="invalid_pass_codes",
            message=f"Unknown pass codes for district '{district.code}': {invalid_passes}",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    valid_road_codes = {r.code for r in roads}
    invalid_roads = [c for c in body.closed_road_codes if c not in valid_road_codes]
    if invalid_roads:
        raise AppError(
            code="invalid_road_codes",
            message=f"Unknown road segment codes for district '{district.code}': {invalid_roads}",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    demos = {
        d.settlement_code: d
        for d in (
            await session.execute(
                select(SettlementDemographics).where(
                    SettlementDemographics.district_code == district.code
                )
            )
        )
        .scalars()
        .all()
    }
    inv_rows = (
        await session.execute(
            select(SettlementInventory).where(
                SettlementInventory.district_code == district.code
            )
        )
    ).scalars().all()
    inv_by_settlement: dict[str, dict[str, SettlementInventory]] = {}
    for row in inv_rows:
        inv_by_settlement.setdefault(row.settlement_code, {})[row.category] = row

    weather_by_code = await get_latest_snapshot_map(session, district.code)

    result = run_winter_digital_twin(
        req=body,
        settlements=settlements,
        passes=passes,
        roads=roads,
        depots=depots,
        weather_by_code=weather_by_code,
        demos_by_code=demos,
        inv_by_settlement=inv_by_settlement,
    )

    run = SimulationRun(
        district_code=district.code,
        name=body.name,
        description=body.description,
        scenario_hash=result["scenario_hash"],
        parameters=body.model_dump(mode="json"),
        baseline_summary=result["baseline_summary"],
        scenario_summary=result["scenario_summary"],
        diff_summary=result["diff_summary"],
        settlement_results=result["settlement_results"],
        provenance=DataProvenance.SYNTHETIC.value,
        is_simulated=True,
        created_by_user_id=actor.id,
    )
    session.add(run)
    await session.flush()

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="twin.scenario_executed",
        resource_type="simulation_run",
        resource_id=str(run.id),
        district_code=district.code,
        provenance=DataProvenance.SYNTHETIC,
        payload={
            "name": run.name,
            "scenario_hash": run.scenario_hash,
            "newly_isolated": result["diff_summary"]["newly_isolated_settlements"],
        },
    )
    await session.commit()
    await session.refresh(run)
    return _to_run_response(run)


@router.get("/districts/{district_code}/scenarios", response_model=list[SimulationRunResponse])
async def list_district_scenarios(
    district_code: str,
    limit: int = Query(default=20, ge=1, le=100),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> list[SimulationRunResponse]:
    assert_district_scope(actor, district_code)
    rows = (
        await session.execute(
            select(SimulationRun)
            .where(SimulationRun.district_code == district_code)
            .order_by(desc(SimulationRun.created_at))
            .limit(limit)
        )
    ).scalars().all()
    return [_to_run_response(r) for r in rows]


@router.get("/scenarios/compare", response_model=ScenarioComparisonResponse)
async def compare_scenarios(
    run_ids: str = Query(..., description="Comma-separated list of 2 to 5 simulation run UUIDs"),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> ScenarioComparisonResponse:
    raw_ids = [part.strip() for part in run_ids.split(",") if part.strip()]
    if len(raw_ids) < 2 or len(raw_ids) > 5:
        raise AppError(
            code="invalid_comparison_count",
            message="Provide between 2 and 5 run_ids for scenario comparison.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    try:
        parsed_ids = [uuid.UUID(val) for val in raw_ids]
    except ValueError as exc:
        raise AppError(
            code="invalid_run_id",
            message="One or more run_ids are not valid UUIDs.",
            status_code=status.HTTP_400_BAD_REQUEST,
        ) from exc

    rows = list(
        (await session.execute(select(SimulationRun).where(SimulationRun.id.in_(parsed_ids))))
        .scalars()
        .all()
    )
    if len(rows) != len(parsed_ids):
        raise AppError(
            code="simulation_run_not_found",
            message="One or more requested simulation runs were not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    districts = {r.district_code for r in rows}
    if len(districts) != 1:
        raise AppError(
            code="cross_district_comparison_unsupported",
            message="All compared scenarios must belong to the same district.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )
    district_code = next(iter(districts))
    assert_district_scope(actor, district_code)

    by_id = {r.id: r for r in rows}
    ordered = [by_id[rid] for rid in parsed_ids]

    summaries = [
        ScenarioComparisonSummary(
            run_id=str(r.id),
            name=r.name,
            scenario_hash=r.scenario_hash,
            duration_hours=int(r.parameters.get("duration_hours", 72)),
            newly_isolated_count=len(r.diff_summary.get("newly_isolated_settlements", [])),
            newly_critical_risk_count=len(
                r.diff_summary.get("newly_critical_risk_settlements", [])
            ),
            newly_critical_shortage_count=len(
                r.diff_summary.get("newly_critical_shortage_settlements", [])
            ),
            mean_risk_score_delta=float(r.diff_summary.get("mean_risk_score_delta", 0.0)),
        )
        for r in ordered
    ]

    settlement_map: dict[str, dict[str, Any]] = {}
    for run in ordered:
        for item in run.settlement_results:
            scode = item["settlement_code"]
            entry = settlement_map.setdefault(
                scode,
                {
                    "settlement_code": scode,
                    "settlement_name": item["settlement_name"],
                    "by_run": {},
                },
            )
            entry["by_run"][str(run.id)] = {
                "scenario_risk_score": item["scenario_risk_score"],
                "risk_score_delta": item["risk_score_delta"],
                "scenario_reachable": item["scenario_reachable"],
                "scenario_min_days_of_supply": item["scenario_min_days_of_supply"],
                "projected_critical_breach_hour": item["projected_critical_breach_hour"],
            }

    return ScenarioComparisonResponse(
        district_code=district_code,
        provenance="synthetic",
        is_simulated=True,
        scenarios=summaries,
        settlement_comparison=sorted(
            settlement_map.values(), key=lambda x: x["settlement_code"]
        ),
    )


@router.get("/scenarios/{run_id}", response_model=SimulationRunResponse)
async def get_scenario_run(
    run_id: uuid.UUID,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> SimulationRunResponse:
    run = await session.get(SimulationRun, run_id)
    if run is None:
        raise AppError(
            code="simulation_run_not_found",
            message=f"Simulation run '{run_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, run.district_code)
    return _to_run_response(run)
