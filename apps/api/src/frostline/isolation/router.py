"""Winter Isolation Risk API endpoints (methodology, rankings, explainability, persist)."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, require_roles
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session
from frostline.geospatial.graph import analyze_district_connectivity
from frostline.geospatial.models import MountainPass, RoadSegment, Settlement, SupplyDepot
from frostline.isolation.engine import (
    ISOLATION_WEIGHTS,
    METHODOLOGY_VERSION,
    RISK_BANDS,
    SURVIVAL_BASELINES,
    SURVIVAL_THRESHOLDS_DAYS,
    evaluate_settlement_isolation,
)
from frostline.isolation.models import IsolationAssessment
from frostline.isolation.schemas import (
    DistrictIsolationResponse,
    IsolationMethodologyResponse,
    SettlementIsolationResponse,
)
from frostline.resources.models import SettlementDemographics
from frostline.weather.service import get_latest_snapshot_map

router = APIRouter(prefix="/isolation", tags=["isolation"])


async def compute_district_isolation(
    session: AsyncSession,
    district_code: str,
) -> tuple[list[SettlementIsolationResponse], datetime]:
    district = await session.get(District, district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    settings = get_settings()
    now = datetime.now(UTC)
    settlements = list(
        (
            await session.execute(
                select(Settlement)
                .where(Settlement.district_code == district_code)
                .order_by(Settlement.code.asc())
            )
        )
        .scalars()
        .all()
    )
    passes = list(
        (
            await session.execute(
                select(MountainPass).where(MountainPass.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )
    roads = list(
        (
            await session.execute(
                select(RoadSegment).where(RoadSegment.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )
    depots = list(
        (
            await session.execute(
                select(SupplyDepot).where(SupplyDepot.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )
    demo_rows = (
        await session.execute(
            select(SettlementDemographics).where(
                SettlementDemographics.district_code == district_code
            )
        )
    ).scalars().all()
    demo_by_code = {d.settlement_code: d for d in demo_rows}
    weather_by_code = await get_latest_snapshot_map(session, district_code)
    passes_by_code = {p.code: p for p in passes}

    connectivity = analyze_district_connectivity(
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
    )

    items = [
        evaluate_settlement_isolation(
            settlement=s,
            connectivity=connectivity,
            passes_by_code=passes_by_code,
            roads=roads,
            depots=depots,
            weather_snapshot=weather_by_code.get(s.code),
            demographics=demo_by_code.get(s.code),
            fresh_minutes=settings.weather_fresh_minutes,
            stale_minutes=settings.weather_stale_minutes,
            now=now,
        )
        for s in settlements
    ]
    items.sort(key=lambda item: (-item.risk_score, item.settlement_code))
    return items, now


@router.get("/methodology", response_model=IsolationMethodologyResponse)
async def get_methodology() -> IsolationMethodologyResponse:
    return IsolationMethodologyResponse(
        methodology_version=METHODOLOGY_VERSION,
        weights=ISOLATION_WEIGHTS,
        risk_bands=RISK_BANDS,
        survival_thresholds_days=SURVIVAL_THRESHOLDS_DAYS,
        survival_baselines=SURVIVAL_BASELINES,
        decision_boundary=(
            "Deterministic decision-support estimates only. All operational dispatches, "
            "evacuations, and road closures require human command authorization."
        ),
    )


@router.get("/districts/{district_code}/rankings", response_model=DistrictIsolationResponse)
async def get_district_isolation_rankings(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> DistrictIsolationResponse:
    items, evaluated_at = await compute_district_isolation(session, district_code)
    return DistrictIsolationResponse(
        district_code=district_code,
        evaluated_at=evaluated_at,
        persisted=False,
        methodology_version=METHODOLOGY_VERSION,
        weights=ISOLATION_WEIGHTS,
        items=items,
    )


@router.get("/settlements/{settlement_code}/explain", response_model=SettlementIsolationResponse)
async def explain_settlement_isolation(
    settlement_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> SettlementIsolationResponse:
    settlement = await session.get(Settlement, settlement_code)
    if settlement is None:
        raise AppError(
            code="settlement_not_found",
            message=f"Settlement '{settlement_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    items, _ = await compute_district_isolation(session, settlement.district_code)
    return next(item for item in items if item.settlement_code == settlement_code)


@router.post("/districts/{district_code}/evaluate", response_model=DistrictIsolationResponse)
async def evaluate_and_persist_district_isolation(
    district_code: str,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> DistrictIsolationResponse:
    assert_district_scope(actor, district_code)
    items, evaluated_at = await compute_district_isolation(session, district_code)

    for item in items:
        session.add(
            IsolationAssessment(
                district_code=district_code,
                settlement_code=item.settlement_code,
                risk_score=item.risk_score,
                risk_band=item.risk_band,
                isolation_likelihood=item.isolation_likelihood,
                confidence=item.confidence,
                factor_contributions=[f.model_dump(mode="json") for f in item.factor_contributions],
                critical_road_dependencies=item.critical_road_dependencies,
                data_limitations=item.data_limitations,
                provenance=DataProvenance.ESTIMATED.value,
                evaluated_by_user_id=actor.id,
                evaluated_at=evaluated_at,
            )
        )

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="isolation.district_evaluated",
        resource_type="district",
        resource_id=district_code,
        district_code=district_code,
        provenance=DataProvenance.ESTIMATED,
        payload={
            "settlements_evaluated": len(items),
            "critical_count": sum(1 for i in items if i.risk_band == "critical"),
            "methodology_version": METHODOLOGY_VERSION,
        },
    )
    await session.commit()

    return DistrictIsolationResponse(
        district_code=district_code,
        evaluated_at=evaluated_at,
        persisted=True,
        methodology_version=METHODOLOGY_VERSION,
        weights=ISOLATION_WEIGHTS,
        items=items,
    )
