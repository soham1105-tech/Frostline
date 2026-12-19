"""Survival resources, demographics, vulnerability priority, and depot staging routes."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, require_roles
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session
from frostline.events.broker import operational_broker
from frostline.events.models import EventSeverity
from frostline.events.publisher import enqueue_domain_event
from frostline.geospatial.models import MountainPass, RoadSegment, Settlement, SupplyDepot
from frostline.isolation.router import compute_district_isolation
from frostline.resources.engine import evaluate_settlement_survival
from frostline.resources.models import (
    DepotInventory,
    InventoryTransaction,
    ResourceCategory,
    SettlementDemographics,
    SettlementInventory,
)
from frostline.resources.schemas import (
    DemographicsResponse,
    DemographicsUpsertRequest,
    DepotStagingPlanResponse,
    DistrictPrioritiesResponse,
    InventoryBatchUpsertRequest,
    InventoryRecordResponse,
    SettlementSurvivalResponse,
)
from frostline.resources.staging import build_depot_staging_plan, compute_district_priorities
from frostline.weather.service import get_latest_snapshot_map

router = APIRouter(prefix="/resources", tags=["resources"])


def _to_demo_response(d: SettlementDemographics) -> DemographicsResponse:
    return DemographicsResponse(
        settlement_code=d.settlement_code,
        district_code=d.district_code,
        total_population=d.total_population,
        households=d.households,
        elderly_count=d.elderly_count,
        children_under_5_count=d.children_under_5_count,
        persons_with_disabilities_count=d.persons_with_disabilities_count,
        pregnant_or_lactating_count=d.pregnant_or_lactating_count,
        chronic_medical_dependent_count=d.chronic_medical_dependent_count,
        vulnerable_total=d.vulnerable_total,
        provenance=DataProvenance(d.provenance),
        source=d.source,
        recorded_at=d.recorded_at,
    )


@router.put(
    "/settlements/{settlement_code}/demographics",
    response_model=DemographicsResponse,
)
async def upsert_settlement_demographics(
    settlement_code: str,
    body: DemographicsUpsertRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> DemographicsResponse:
    settlement = await session.get(Settlement, settlement_code)
    if settlement is None:
        raise AppError(
            code="settlement_not_found",
            message=f"Settlement '{settlement_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, settlement.district_code)

    now = datetime.now(UTC)
    existing = await session.get(SettlementDemographics, settlement_code)
    if existing is None:
        existing = SettlementDemographics(
            settlement_code=settlement_code,
            district_code=settlement.district_code,
            total_population=body.total_population,
            households=body.households,
            elderly_count=body.elderly_count,
            children_under_5_count=body.children_under_5_count,
            persons_with_disabilities_count=body.persons_with_disabilities_count,
            pregnant_or_lactating_count=body.pregnant_or_lactating_count,
            chronic_medical_dependent_count=body.chronic_medical_dependent_count,
            provenance=body.provenance.value,
            source=body.source,
            updated_by_user_id=actor.id,
            recorded_at=now,
        )
        session.add(existing)
    else:
        existing.total_population = body.total_population
        existing.households = body.households
        existing.elderly_count = body.elderly_count
        existing.children_under_5_count = body.children_under_5_count
        existing.persons_with_disabilities_count = body.persons_with_disabilities_count
        existing.pregnant_or_lactating_count = body.pregnant_or_lactating_count
        existing.chronic_medical_dependent_count = body.chronic_medical_dependent_count
        existing.provenance = body.provenance.value
        existing.source = body.source
        existing.updated_by_user_id = actor.id
        existing.recorded_at = now

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="resources.demographics_updated",
        resource_type="settlement_demographics",
        resource_id=settlement_code,
        district_code=settlement.district_code,
        provenance=body.provenance,
        payload={
            "total_population": body.total_population,
            "households": body.households,
            "source": body.source,
        },
    )
    await session.commit()
    await session.refresh(existing)
    return _to_demo_response(existing)


@router.get(
    "/settlements/{settlement_code}/demographics",
    response_model=DemographicsResponse,
)
async def get_settlement_demographics(
    settlement_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> DemographicsResponse:
    demo = await session.get(SettlementDemographics, settlement_code)
    if demo is None:
        raise AppError(
            code="demographics_not_recorded",
            message=f"No demographic profile recorded for settlement '{settlement_code}'.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return _to_demo_response(demo)


@router.put(
    "/settlements/{settlement_code}/inventory",
    response_model=list[InventoryRecordResponse],
)
async def upsert_settlement_inventory(
    settlement_code: str,
    body: InventoryBatchUpsertRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> list[InventoryRecordResponse]:
    settlement = await session.get(Settlement, settlement_code)
    if settlement is None:
        raise AppError(
            code="settlement_not_found",
            message=f"Settlement '{settlement_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, settlement.district_code)

    now = datetime.now(UTC)
    existing_rows = (
        await session.execute(
            select(SettlementInventory).where(
                SettlementInventory.settlement_code == settlement_code
            )
        )
    ).scalars().all()
    by_cat = {r.category: r for r in existing_rows}

    updated: list[InventoryRecordResponse] = []
    for item in body.items:
        row = by_cat.get(item.category.value)
        prev_qty = row.quantity if row else None
        if row is None:
            row = SettlementInventory(
                district_code=settlement.district_code,
                settlement_code=settlement_code,
                category=item.category.value,
                quantity=item.quantity,
                unit=item.unit,
                provenance=body.provenance.value,
                source=body.source,
                updated_by_user_id=actor.id,
                recorded_at=now,
            )
            session.add(row)
        else:
            row.quantity = item.quantity
            row.unit = item.unit
            row.provenance = body.provenance.value
            row.source = body.source
            row.updated_by_user_id = actor.id
            row.recorded_at = now

        session.add(
            InventoryTransaction(
                district_code=settlement.district_code,
                target_type="settlement",
                target_code=settlement_code,
                category=item.category.value,
                previous_quantity=prev_qty,
                resulting_quantity=item.quantity,
                unit=item.unit,
                reason=body.reason,
                provenance=body.provenance.value,
                source=body.source,
                actor_user_id=actor.id,
                created_at=now,
            )
        )
        updated.append(
            InventoryRecordResponse(
                target_code=settlement_code,
                category=ResourceCategory(item.category.value),
                quantity=item.quantity,
                unit=item.unit,
                provenance=body.provenance,
                source=body.source,
                recorded_at=now,
            )
        )

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="resources.settlement_inventory_updated",
        resource_type="settlement_inventory",
        resource_id=settlement_code,
        district_code=settlement.district_code,
        provenance=body.provenance,
        payload={
            "categories": [i.category.value for i in body.items],
            "source": body.source,
            "reason": body.reason,
        },
    )
    inv_evt = await enqueue_domain_event(
        session,
        event_type="resource.inventory_updated",
        district_code=settlement.district_code,
        aggregate_type="settlement_inventory",
        aggregate_id=settlement_code,
        severity=EventSeverity.INFO,
        provenance=body.provenance,
        actor_user_id=actor.id,
        payload={
            "settlement_code": settlement_code,
            "categories": [i.category.value for i in body.items],
            "source": body.source,
        },
    )
    await session.commit()
    operational_broker.notify(settlement.district_code, inv_evt.sequence_no)
    return updated


@router.put(
    "/depots/{depot_code}/inventory",
    response_model=list[InventoryRecordResponse],
)
async def upsert_depot_inventory(
    depot_code: str,
    body: InventoryBatchUpsertRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> list[InventoryRecordResponse]:
    depot = await session.get(SupplyDepot, depot_code)
    if depot is None:
        raise AppError(
            code="depot_not_found",
            message=f"Supply depot '{depot_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, depot.district_code)

    now = datetime.now(UTC)
    existing_rows = (
        await session.execute(
            select(DepotInventory).where(DepotInventory.depot_code == depot_code)
        )
    ).scalars().all()
    by_cat = {r.category: r for r in existing_rows}

    updated: list[InventoryRecordResponse] = []
    for item in body.items:
        row = by_cat.get(item.category.value)
        prev_qty = row.quantity if row else None
        if row is None:
            row = DepotInventory(
                district_code=depot.district_code,
                depot_code=depot_code,
                category=item.category.value,
                quantity=item.quantity,
                unit=item.unit,
                provenance=body.provenance.value,
                source=body.source,
                updated_by_user_id=actor.id,
                recorded_at=now,
            )
            session.add(row)
        else:
            row.quantity = item.quantity
            row.unit = item.unit
            row.provenance = body.provenance.value
            row.source = body.source
            row.updated_by_user_id = actor.id
            row.recorded_at = now

        session.add(
            InventoryTransaction(
                district_code=depot.district_code,
                target_type="depot",
                target_code=depot_code,
                category=item.category.value,
                previous_quantity=prev_qty,
                resulting_quantity=item.quantity,
                unit=item.unit,
                reason=body.reason,
                provenance=body.provenance.value,
                source=body.source,
                actor_user_id=actor.id,
                created_at=now,
            )
        )
        updated.append(
            InventoryRecordResponse(
                target_code=depot_code,
                category=ResourceCategory(item.category.value),
                quantity=item.quantity,
                unit=item.unit,
                provenance=body.provenance,
                source=body.source,
                recorded_at=now,
            )
        )

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="resources.depot_inventory_updated",
        resource_type="depot_inventory",
        resource_id=depot_code,
        district_code=depot.district_code,
        provenance=body.provenance,
        payload={"categories": [i.category.value for i in body.items], "source": body.source},
    )
    await session.commit()
    return updated


@router.get(
    "/settlements/{settlement_code}/survival",
    response_model=SettlementSurvivalResponse,
)
async def get_settlement_survival(
    settlement_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> SettlementSurvivalResponse:
    settlement = await session.get(Settlement, settlement_code)
    if settlement is None:
        raise AppError(
            code="settlement_not_found",
            message=f"Settlement '{settlement_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )

    demo = await session.get(SettlementDemographics, settlement_code)
    inv_rows = (
        await session.execute(
            select(SettlementInventory).where(
                SettlementInventory.settlement_code == settlement_code
            )
        )
    ).scalars().all()
    weather_map = await get_latest_snapshot_map(session, settlement.district_code)

    return evaluate_settlement_survival(
        settlement=settlement,
        demographics=demo,
        inventories_by_category={r.category: r for r in inv_rows},
        weather_snapshot=weather_map.get(settlement_code),
    )


async def _load_district_survival_context(
    session: AsyncSession, district_code: str
):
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
    demos = {
        d.settlement_code: d
        for d in (
            await session.execute(
                select(SettlementDemographics).where(
                    SettlementDemographics.district_code == district_code
                )
            )
        )
        .scalars()
        .all()
    }
    inv_rows = (
        await session.execute(
            select(SettlementInventory).where(
                SettlementInventory.district_code == district_code
            )
        )
    ).scalars().all()
    inv_by_settlement: dict[str, dict[str, SettlementInventory]] = {}
    for row in inv_rows:
        inv_by_settlement.setdefault(row.settlement_code, {})[row.category] = row

    weather_map = await get_latest_snapshot_map(session, district_code)
    now = datetime.now(UTC)

    survival_by_code = {
        s.code: evaluate_settlement_survival(
            settlement=s,
            demographics=demos.get(s.code),
            inventories_by_category=inv_by_settlement.get(s.code, {}),
            weather_snapshot=weather_map.get(s.code),
            now=now,
        )
        for s in settlements
    }
    return settlements, demos, survival_by_code, now


@router.get("/districts/{district_code}/shortages", response_model=list[SettlementSurvivalResponse])
async def get_district_shortages(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> list[SettlementSurvivalResponse]:
    _, _, survival_by_code, _ = await _load_district_survival_context(session, district_code)
    items = list(survival_by_code.values())
    items.sort(
        key=lambda x: (
            x.min_days_of_supply if x.min_days_of_supply is not None else float("inf"),
            x.settlement_code,
        )
    )
    return items


@router.get("/districts/{district_code}/priorities", response_model=DistrictPrioritiesResponse)
async def get_district_priorities(
    district_code: str,
    session: AsyncSession = Depends(get_db_session),
) -> DistrictPrioritiesResponse:
    _, demos, survival_by_code, now = await _load_district_survival_context(session, district_code)
    iso_items, _ = await compute_district_isolation(session, district_code)
    iso_by_code = {item.settlement_code: item for item in iso_items}
    return compute_district_priorities(
        district_code=district_code,
        isolation_by_code=iso_by_code,
        survival_by_code=survival_by_code,
        demographics_by_code=demos,
        now=now,
    )


@router.get("/districts/{district_code}/staging-plan", response_model=DepotStagingPlanResponse)
async def get_district_staging_plan(
    district_code: str,
    target_days: float = Query(default=14.0, gt=0.0, le=90.0),
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> DepotStagingPlanResponse:
    assert_district_scope(actor, district_code)

    settlements, demos, survival_by_code, now = await _load_district_survival_context(
        session, district_code
    )
    iso_items, _ = await compute_district_isolation(session, district_code)
    priorities = compute_district_priorities(
        district_code=district_code,
        isolation_by_code={item.settlement_code: item for item in iso_items},
        survival_by_code=survival_by_code,
        demographics_by_code=demos,
        now=now,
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
    depot_invs = list(
        (
            await session.execute(
                select(DepotInventory).where(DepotInventory.district_code == district_code)
            )
        )
        .scalars()
        .all()
    )

    return build_depot_staging_plan(
        district_code=district_code,
        target_days=target_days,
        priorities=priorities,
        survival_by_code=survival_by_code,
        settlements=settlements,
        passes=passes,
        roads=roads,
        depots=depots,
        depot_inventories=depot_invs,
        now=now,
    )
