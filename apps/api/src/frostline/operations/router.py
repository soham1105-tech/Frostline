"""Operational alerts and command action lifecycle HTTP routes."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, status
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.auth.dependencies import assert_district_scope, require_roles
from frostline.core.errors import AppError
from frostline.db.models import User, UserRole
from frostline.db.session import get_db_session
from frostline.geospatial.models import Settlement
from frostline.operations.models import OperationalAction, OperationalAlert
from frostline.operations.schemas import (
    ActionCreateRequest,
    ActionResponse,
    ActionTransitionRequest,
    AlertEvaluationResponse,
    AlertResponse,
)
from frostline.operations.service import (
    create_operational_action,
    evaluate_district_alerts,
    to_action_response,
    to_alert_response,
    transition_operational_action,
)

router = APIRouter(prefix="/ops", tags=["operations"])


@router.post(
    "/districts/{district_code}/alerts/evaluate",
    response_model=AlertEvaluationResponse,
)
async def evaluate_alerts(
    district_code: str,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> AlertEvaluationResponse:
    assert_district_scope(actor, district_code)
    return await evaluate_district_alerts(session, district_code=district_code, actor=actor)


@router.get("/districts/{district_code}/alerts", response_model=list[AlertResponse])
async def list_district_alerts(
    district_code: str,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> list[AlertResponse]:
    assert_district_scope(actor, district_code)
    rows = (
        await session.execute(
            select(OperationalAlert)
            .where(OperationalAlert.district_code == district_code)
            .order_by(desc(OperationalAlert.last_evaluated_at))
        )
    ).scalars().all()
    return [to_alert_response(a) for a in rows]


@router.post("/actions", response_model=ActionResponse, status_code=status.HTTP_201_CREATED)
async def create_action(
    body: ActionCreateRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> ActionResponse:
    assert_district_scope(actor, body.district_code)
    settlement = await session.get(Settlement, body.settlement_code)
    if settlement is None or settlement.district_code != body.district_code:
        raise AppError(
            code="settlement_not_found",
            message=(
                f"Settlement '{body.settlement_code}' not found in district '{body.district_code}'."
            ),
            status_code=status.HTTP_404_NOT_FOUND,
        )
    return await create_operational_action(session, body=body, actor=actor)


@router.get("/districts/{district_code}/actions", response_model=list[ActionResponse])
async def list_district_actions(
    district_code: str,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> list[ActionResponse]:
    assert_district_scope(actor, district_code)
    rows = (
        await session.execute(
            select(OperationalAction)
            .where(OperationalAction.district_code == district_code)
            .order_by(desc(OperationalAction.created_at))
        )
    ).scalars().all()
    return [await to_action_response(session, a) for a in rows]


@router.get("/actions/{action_id}", response_model=ActionResponse)
async def get_action(
    action_id: uuid.UUID,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> ActionResponse:
    action = await session.get(OperationalAction, action_id)
    if action is None:
        raise AppError(
            code="action_not_found",
            message=f"Operational action '{action_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, action.district_code)
    return await to_action_response(session, action)


@router.post("/actions/{action_id}/transition", response_model=ActionResponse)
async def transition_action(
    action_id: uuid.UUID,
    body: ActionTransitionRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> ActionResponse:
    return await transition_operational_action(
        session, action_id=action_id, body=body, actor=actor
    )
