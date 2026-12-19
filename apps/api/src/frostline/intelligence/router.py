"""Stage 7 Emergency Intelligence & Geospatial API Router."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, require_roles
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session
from frostline.events.broker import operational_broker
from frostline.events.models import EventSeverity
from frostline.events.publisher import enqueue_domain_event
from frostline.geospatial.graph import analyze_district_connectivity
from frostline.geospatial.models import (
    MountainPass,
    RoadSegment,
    Settlement,
    SupplyDepot,
)
from frostline.intelligence.allocation import build_enhanced_resource_allocation
from frostline.intelligence.geospatial_risk import (
    compute_settlement_geospatial_risk_zones,
    detect_blocked_roads_postgis,
)
from frostline.intelligence.prioritisation import compute_prioritised_emergency_queue
from frostline.intelligence.routing import (
    ROUTING_ASSUMPTIONS,
    compute_settlement_evacuation_plan,
)
from frostline.intelligence.schemas import (
    ApproveRecommendationDraftRequest,
    ApproveRecommendationDraftResponse,
    DistrictGeospatialIntelligenceResponse,
    EnhancedResourceAllocationResponse,
    PrioritisedEmergencyQueueResponse,
    SettlementEvacuationPlanResponse,
)
from frostline.isolation.engine import evaluate_settlement_isolation
from frostline.operations.models import ActionStatus, ActionStatusHistory, OperationalAction
from frostline.resources.engine import evaluate_settlement_survival
from frostline.resources.models import (
    DepotInventory,
    SettlementDemographics,
    SettlementInventory,
)
from frostline.weather.service import get_latest_snapshot_map

router = APIRouter(prefix="/intelligence", tags=["emergency-intelligence"])

STAGE7_METHODOLOGY_VERSION = "frostline-geospatial-intelligence-v1.0"
STAGE7_HUMAN_APPROVAL_NOTICE = (
    "All Stage 7 geospatial risk zones, evacuation corridors, incident rankings, and resource "
    "allocations are deterministic decision-support recommendations. Automated engines never "
    "authorize emergency dispatch or road closure orders; human command approval is mandatory."
)


async def _load_district_context(session: AsyncSession, district_code: str):
    district = await session.get(District, district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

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
                select(MountainPass)
                .where(MountainPass.district_code == district_code)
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
                .where(RoadSegment.district_code == district_code)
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
                .where(SupplyDepot.district_code == district_code)
                .order_by(SupplyDepot.code.asc())
            )
        )
        .scalars()
        .all()
    )
    demographics_rows = (
        (
            await session.execute(
                select(SettlementDemographics).where(
                    SettlementDemographics.district_code == district_code
                )
            )
        )
        .scalars()
        .all()
    )
    demographics_by_code = {d.settlement_code: d for d in demographics_rows}

    inv_rows = (
        (
            await session.execute(
                select(SettlementInventory).where(
                    SettlementInventory.district_code == district_code
                )
            )
        )
        .scalars()
        .all()
    )
    inv_by_settlement: dict[str, dict[str, SettlementInventory]] = {}
    for inv in inv_rows:
        inv_by_settlement.setdefault(inv.settlement_code, {})[inv.category] = inv

    depot_inventories = list(
        (
            await session.execute(
                select(DepotInventory).where(DepotInventory.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )
    weather_by_code = await get_latest_snapshot_map(session, district_code)

    settings = get_settings()
    now = datetime.now(UTC)
    connectivity = analyze_district_connectivity(
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
    )
    passes_by_code = {p.code: p for p in passes}
    isolation_by_code = {
        s.code: evaluate_settlement_isolation(
            settlement=s,
            connectivity=connectivity,
            passes_by_code=passes_by_code,
            roads=roads,
            depots=depots,
            weather_snapshot=weather_by_code.get(s.code),
            demographics=demographics_by_code.get(s.code),
            fresh_minutes=settings.weather_fresh_minutes,
            stale_minutes=settings.weather_stale_minutes,
            now=now,
        )
        for s in settlements
    }
    survival_by_code = {
        s.code: evaluate_settlement_survival(
            settlement=s,
            demographics=demographics_by_code.get(s.code),
            inventories_by_category=inv_by_settlement.get(s.code, {}),
            weather_snapshot=weather_by_code.get(s.code),
            now=now,
        )
        for s in settlements
    }

    return (
        now,
        settlements,
        passes,
        roads,
        depots,
        demographics_by_code,
        depot_inventories,
        weather_by_code,
        isolation_by_code,
        survival_by_code,
    )


@router.get(
    "/districts/{district_code}/summary",
    response_model=DistrictGeospatialIntelligenceResponse,
)
async def get_district_geospatial_intelligence(
    district_code: str,
    target_days: float = Query(default=10.0, gt=0.0, le=60.0),
    avoid_suspected_blockages: bool = Query(default=False),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> DistrictGeospatialIntelligenceResponse:
    assert_district_scope(actor, district_code)
    (
        now,
        settlements,
        passes,
        roads,
        depots,
        demographics_by_code,
        depot_inventories,
        weather_by_code,
        isolation_by_code,
        survival_by_code,
    ) = await _load_district_context(session, district_code)

    blocked_roads = await detect_blocked_roads_postgis(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        now=now,
    )
    prioritised = await compute_prioritised_emergency_queue(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        survival_by_code=survival_by_code,
        now=now,
    )
    risk_zones = await compute_settlement_geospatial_risk_zones(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        isolation_by_code=isolation_by_code,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        blocked_roads=blocked_roads,
        prioritised_incidents=prioritised.items,
        avoid_suspected_blockages=avoid_suspected_blockages,
        now=now,
    )
    allocations = build_enhanced_resource_allocation(
        district_code=district_code,
        target_days=target_days,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        depot_inventories=depot_inventories,
        isolation_by_code=isolation_by_code,
        survival_by_code=survival_by_code,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        blocked_roads=blocked_roads,
        prioritised_incidents=prioritised.items,
        avoid_suspected_blockages=avoid_suspected_blockages,
        now=now,
    )

    total_pop = sum(z.exposed_population or 0 for z in risk_zones)
    verified_pop_count = sum(1 for z in risk_zones if z.exposure_basis == "verified_demographics")
    census_fallback_count = sum(1 for z in risk_zones if z.exposure_basis == "census_2011_fallback")

    return DistrictGeospatialIntelligenceResponse(
        district_code=district_code,
        evaluated_at=now,
        methodology_version=STAGE7_METHODOLOGY_VERSION,
        deterministic_offline_capable=True,
        requires_human_approval=True,
        advisory_notice=STAGE7_HUMAN_APPROVAL_NOTICE,
        total_verified_or_census_population_exposed=total_pop,
        verified_population_settlements=verified_pop_count,
        census_fallback_settlements=census_fallback_count,
        confirmed_blocked_roads=sum(
            1 for b in blocked_roads if b.detection_state == "confirmed_blocked"
        ),
        suspected_blocked_roads=sum(
            1 for b in blocked_roads if b.detection_state == "suspected_blocked_unverified"
        ),
        cut_off_settlements=sum(
            1 for z in risk_zones if z.evacuation_feasibility == "airlift_or_clearance_required"
        ),
        blocked_roads=blocked_roads,
        settlement_risk_zones=risk_zones,
        prioritised_incidents=prioritised,
        resource_allocations=allocations,
        assumptions=[
            *ROUTING_ASSUMPTIONS,
            "Population exposure uses verified demographics where recorded and explicitly labelled "
            "Census of India 2011 fallback where unrecorded.",
            "Unverified citizen blockage reports within 3 km flag suspected corridors without "
            "automatically modifying official BRO/police road statuses.",
        ],
    )


@router.get(
    "/districts/{district_code}/routes/evacuation",
    response_model=SettlementEvacuationPlanResponse,
)
async def get_settlement_evacuation_routes(
    district_code: str,
    origin_settlement_code: str = Query(..., min_length=2, max_length=40),
    target_settlement_code: str | None = Query(default=None, min_length=2, max_length=40),
    avoid_suspected_blockages: bool = Query(default=False),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> SettlementEvacuationPlanResponse:
    assert_district_scope(actor, district_code)
    (
        now,
        settlements,
        passes,
        roads,
        depots,
        _,
        _,
        weather_by_code,
        _,
        _,
    ) = await _load_district_context(session, district_code)

    origin = next((s for s in settlements if s.code == origin_settlement_code), None)
    if origin is None:
        raise AppError(
            code="settlement_not_found",
            message=(
                f"Settlement '{origin_settlement_code}' not found in district '{district_code}'."
            ),
            status_code=status.HTTP_404_NOT_FOUND,
        )

    blocked_roads = await detect_blocked_roads_postgis(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        now=now,
    )
    wx = weather_by_code.get(origin.code)
    heavy_snow = bool(wx and (wx.next_24h_snowfall_cm or 0.0) >= 10.0)

    return compute_settlement_evacuation_plan(
        district_code=district_code,
        origin=origin,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        blocked_roads=blocked_roads,
        target_settlement_code=target_settlement_code,
        avoid_suspected_blockages=avoid_suspected_blockages,
        heavy_snow_advisory=heavy_snow,
        now=now,
    )


@router.get(
    "/districts/{district_code}/incidents/prioritised",
    response_model=PrioritisedEmergencyQueueResponse,
)
async def get_prioritised_incidents(
    district_code: str,
    window_hours: int = Query(default=168, ge=1, le=720),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> PrioritisedEmergencyQueueResponse:
    assert_district_scope(actor, district_code)
    (
        now,
        settlements,
        passes,
        roads,
        depots,
        demographics_by_code,
        _,
        weather_by_code,
        _,
        survival_by_code,
    ) = await _load_district_context(session, district_code)

    return await compute_prioritised_emergency_queue(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        survival_by_code=survival_by_code,
        window_hours=window_hours,
        now=now,
    )


@router.get(
    "/districts/{district_code}/resource-allocation",
    response_model=EnhancedResourceAllocationResponse,
)
async def get_enhanced_resource_allocation(
    district_code: str,
    target_days: float = Query(default=10.0, gt=0.0, le=60.0),
    avoid_suspected_blockages: bool = Query(default=False),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> EnhancedResourceAllocationResponse:
    assert_district_scope(actor, district_code)
    (
        now,
        settlements,
        passes,
        roads,
        depots,
        demographics_by_code,
        depot_inventories,
        weather_by_code,
        isolation_by_code,
        survival_by_code,
    ) = await _load_district_context(session, district_code)

    blocked_roads = await detect_blocked_roads_postgis(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        now=now,
    )
    prioritised = await compute_prioritised_emergency_queue(
        session,
        district_code=district_code,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        survival_by_code=survival_by_code,
        now=now,
    )
    return build_enhanced_resource_allocation(
        district_code=district_code,
        target_days=target_days,
        settlements=settlements,
        passes=passes,
        road_segments=roads,
        depots=depots,
        depot_inventories=depot_inventories,
        isolation_by_code=isolation_by_code,
        survival_by_code=survival_by_code,
        demographics_by_code=demographics_by_code,
        weather_by_code=weather_by_code,
        blocked_roads=blocked_roads,
        prioritised_incidents=prioritised.items,
        avoid_suspected_blockages=avoid_suspected_blockages,
        now=now,
    )


@router.post(
    "/districts/{district_code}/recommendations/approve-draft",
    response_model=ApproveRecommendationDraftResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_human_approved_action_draft(
    district_code: str,
    body: ApproveRecommendationDraftRequest,
    actor: User = Depends(require_roles(UserRole.COMMANDER, UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> ApproveRecommendationDraftResponse:
    """Convert an explainable recommendation into an OPEN operational action draft (audited)."""
    assert_district_scope(actor, district_code)

    settlement = await session.get(Settlement, body.settlement_code)
    if settlement is None or settlement.district_code != district_code:
        raise AppError(
            code="settlement_not_found",
            message=f"Settlement '{body.settlement_code}' not found in district '{district_code}'.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    now = datetime.now(UTC)
    desc_parts = [f"[{body.priority} {body.recommendation_type}] {body.rationale}"]
    if body.estimated_quantity_note:
        desc_parts.append(f"Scope: {body.estimated_quantity_note}")
    if body.source_reference:
        desc_parts.append(f"Ref: {body.source_reference}")

    action = OperationalAction(
        district_code=district_code,
        settlement_code=settlement.code,
        action_type=body.recommendation_type,
        title=body.title[:200],
        description=" | ".join(desc_parts)[:1000],
        status=ActionStatus.OPEN.value,
        version=1,
        created_by_user_id=actor.id,
        provenance=DataProvenance.VERIFIED.value,
        created_at=now,
        updated_at=now,
    )
    session.add(action)
    await session.flush()

    session.add(
        ActionStatusHistory(
            action_id=action.id,
            from_status=None,
            to_status=ActionStatus.OPEN.value,
            actor_user_id=actor.id,
            actor_role=actor.role_enum.value,
            notes=(
                "Commander converted explainable intelligence recommendation into OPEN draft; "
                "separate explicit dispatch approval remains mandatory."
            ),
            evidence={
                "recommendation_type": body.recommendation_type,
                "priority": body.priority,
                "source_reference": body.source_reference,
            },
            created_at=now,
        )
    )

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="intelligence.recommendation_drafted",
        resource_type="operational_action",
        resource_id=str(action.id),
        district_code=district_code,
        provenance=DataProvenance.VERIFIED,
        payload={
            "settlement_code": settlement.code,
            "recommendation_type": body.recommendation_type,
            "priority": body.priority,
            "source_reference": body.source_reference,
            "status": ActionStatus.OPEN.value,
        },
    )

    evt = await enqueue_domain_event(
        session,
        event_type="operational.action_drafted_from_intelligence",
        district_code=district_code,
        aggregate_type="operational_action",
        aggregate_id=str(action.id),
        severity=EventSeverity.HIGH if body.priority in {"P0", "P1"} else EventSeverity.INFO,
        provenance=DataProvenance.VERIFIED,
        actor_user_id=actor.id,
        payload={
            "action_id": str(action.id),
            "settlement_code": settlement.code,
            "recommendation_type": body.recommendation_type,
            "priority": body.priority,
            "status": ActionStatus.OPEN.value,
        },
    )

    await session.commit()
    operational_broker.notify(district_code, evt.sequence_no)

    return ApproveRecommendationDraftResponse(
        action_id=action.id,
        district_code=district_code,
        settlement_code=settlement.code,
        status=action.status,
        title=action.title,
        requires_dispatch_approval=True,
        audit_recorded=True,
        advisory_notice=(
            "Action created in OPEN status. Explicit Commander approval via the operational "
            "dispatch workflow is still required before moving personnel or supplies."
        ),
    )
