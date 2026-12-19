"""Operational alert deduplication and atomic state-machine transition services."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from fastapi import status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import User, UserRole
from frostline.events.broker import operational_broker
from frostline.events.models import EventSeverity
from frostline.events.publisher import enqueue_domain_event
from frostline.isolation.router import compute_district_isolation
from frostline.operations.models import (
    ActionStatus,
    ActionStatusHistory,
    AlertStatus,
    OperationalAction,
    OperationalAlert,
)
from frostline.operations.schemas import (
    ActionCreateRequest,
    ActionHistoryItem,
    ActionResponse,
    ActionTransitionRequest,
    AlertEvaluationResponse,
    AlertResponse,
)
from frostline.resources.router import _load_district_survival_context

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    ActionStatus.OPEN.value: {ActionStatus.ACKNOWLEDGED.value},
    ActionStatus.ACKNOWLEDGED.value: {ActionStatus.DISPATCHED.value},
    ActionStatus.DISPATCHED.value: {ActionStatus.VERIFIED.value},
    ActionStatus.VERIFIED.value: {ActionStatus.CLOSED.value},
    ActionStatus.CLOSED.value: set(),
}

APPROVAL_REQUIRED_STATES = {
    ActionStatus.DISPATCHED.value,
    ActionStatus.CLOSED.value,
}


def to_alert_response(a: OperationalAlert) -> AlertResponse:
    return AlertResponse(
        id=a.id,
        district_code=a.district_code,
        settlement_code=a.settlement_code,
        alert_type=a.alert_type,
        severity=a.severity,
        status=AlertStatus(a.status),
        dedupe_key=a.dedupe_key,
        title=a.title,
        explanation=a.explanation,
        evidence=a.evidence,
        provenance=DataProvenance(a.provenance),
        created_at=a.created_at,
        last_evaluated_at=a.last_evaluated_at,
        resolved_at=a.resolved_at,
    )


async def to_action_response(session: AsyncSession, action: OperationalAction) -> ActionResponse:
    hist_rows = (
        await session.execute(
            select(ActionStatusHistory)
            .where(ActionStatusHistory.action_id == action.id)
            .order_by(ActionStatusHistory.created_at.asc())
        )
    ).scalars().all()
    return ActionResponse(
        id=action.id,
        district_code=action.district_code,
        settlement_code=action.settlement_code,
        alert_id=action.alert_id,
        action_type=action.action_type,
        title=action.title,
        description=action.description,
        status=ActionStatus(action.status),
        version=action.version,
        assigned_to_user_id=action.assigned_to_user_id,
        created_by_user_id=action.created_by_user_id,
        dispatch_approved_by_user_id=action.dispatch_approved_by_user_id,
        closure_approved_by_user_id=action.closure_approved_by_user_id,
        provenance=DataProvenance(action.provenance),
        created_at=action.created_at,
        updated_at=action.updated_at,
        closed_at=action.closed_at,
        history=[
            ActionHistoryItem(
                id=h.id,
                from_status=h.from_status,
                to_status=ActionStatus(h.to_status),
                actor_user_id=h.actor_user_id,
                actor_role=h.actor_role,
                notes=h.notes,
                evidence=h.evidence,
                human_approval_confirmed=h.human_approval_confirmed,
                created_at=h.created_at,
            )
            for h in hist_rows
        ],
    )


async def evaluate_district_alerts(
    session: AsyncSession,
    *,
    district_code: str,
    actor: User,
) -> AlertEvaluationResponse:
    """Deterministically generate/update explainable alerts without duplicating active alerts."""
    iso_items, now = await compute_district_isolation(session, district_code)
    _, _, survival_by_code, _ = await _load_district_survival_context(session, district_code)

    candidates: list[dict[str, Any]] = []
    for iso in iso_items:
        if iso.risk_band == "critical" or iso.isolation_likelihood == "imminent":
            candidates.append(
                {
                    "settlement_code": iso.settlement_code,
                    "alert_type": "isolation_risk",
                    "severity": "critical" if iso.risk_band == "critical" else "high",
                    "dedupe_key": f"{district_code}:{iso.settlement_code}:isolation_critical",
                    "title": f"Critical winter isolation risk at {iso.settlement_name}",
                    "explanation": (
                        f"Isolation risk score {iso.risk_score}/100 ({iso.risk_band}, "
                        f"likelihood={iso.isolation_likelihood}, confidence={iso.confidence})."
                    ),
                    "evidence": {
                        "risk_score": iso.risk_score,
                        "risk_band": iso.risk_band,
                        "isolation_likelihood": iso.isolation_likelihood,
                        "confidence": iso.confidence,
                        "critical_road_dependencies": iso.critical_road_dependencies,
                    },
                }
            )

        surv = survival_by_code[iso.settlement_code]
        for cat in surv.categories:
            if cat.shortage_status in {"critical", "warning"}:
                sev = "critical" if cat.shortage_status == "critical" else "high"
                candidates.append(
                    {
                        "settlement_code": iso.settlement_code,
                        "alert_type": "resource_shortage",
                        "severity": sev,
                        "dedupe_key": (
                            f"{district_code}:{iso.settlement_code}:shortage:{cat.category.value}"
                        ),
                        "title": (
                            f"{sev.title()} {cat.category.value.replace('_', ' ')} "
                            f"shortage at {iso.settlement_name}"
                        ),
                        "explanation": (
                            f"Estimated {cat.days_of_supply_remaining} days of "
                            f"{cat.category.value} remaining (burn rate {cat.daily_burn_rate} "
                            f"{cat.unit}/day)."
                        ),
                        "evidence": {
                            "category": cat.category.value,
                            "current_quantity": cat.current_quantity,
                            "unit": cat.unit,
                            "daily_burn_rate": cat.daily_burn_rate,
                            "days_of_supply_remaining": cat.days_of_supply_remaining,
                            "shortage_status": cat.shortage_status,
                        },
                    }
                )

    existing_active = (
        await session.execute(
            select(OperationalAlert)
            .where(OperationalAlert.district_code == district_code)
            .where(OperationalAlert.status != AlertStatus.RESOLVED.value)
        )
    ).scalars().all()
    by_dedupe = {a.dedupe_key: a for a in existing_active}

    created_count = 0
    updated_count = 0

    for cand in candidates:
        existing = by_dedupe.get(cand["dedupe_key"])
        if existing is None:
            alert = OperationalAlert(
                district_code=district_code,
                settlement_code=cand["settlement_code"],
                alert_type=cand["alert_type"],
                severity=cand["severity"],
                status=AlertStatus.ACTIVE.value,
                dedupe_key=cand["dedupe_key"],
                title=cand["title"],
                explanation=cand["explanation"],
                evidence=cand["evidence"],
                provenance=DataProvenance.ESTIMATED.value,
                created_at=now,
                last_evaluated_at=now,
            )
            session.add(alert)
            created_count += 1
        else:
            existing.severity = cand["severity"]
            existing.title = cand["title"]
            existing.explanation = cand["explanation"]
            existing.evidence = cand["evidence"]
            existing.last_evaluated_at = now
            updated_count += 1

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="ops.alerts_evaluated",
        resource_type="district_alerts",
        resource_id=district_code,
        district_code=district_code,
        provenance=DataProvenance.ESTIMATED,
        payload={"created_count": created_count, "updated_count": updated_count},
    )
    alert_evt = await enqueue_domain_event(
        session,
        event_type="operations.alert_evaluated",
        district_code=district_code,
        aggregate_type="district_alerts",
        aggregate_id=district_code,
        severity=EventSeverity.HIGH if created_count > 0 else EventSeverity.INFO,
        provenance=DataProvenance.ESTIMATED,
        actor_user_id=actor.id,
        payload={
            "created_count": created_count,
            "updated_count": updated_count,
            "candidate_count": len(candidates),
        },
    )
    await session.commit()
    operational_broker.notify(district_code, alert_evt.sequence_no)

    active_rows = (
        await session.execute(
            select(OperationalAlert)
            .where(OperationalAlert.district_code == district_code)
            .where(OperationalAlert.status != AlertStatus.RESOLVED.value)
            .order_by(OperationalAlert.created_at.asc())
        )
    ).scalars().all()

    return AlertEvaluationResponse(
        district_code=district_code,
        evaluated_at=now,
        created_count=created_count,
        updated_count=updated_count,
        active_alerts=[to_alert_response(a) for a in active_rows],
    )


async def create_operational_action(
    session: AsyncSession,
    *,
    body: ActionCreateRequest,
    actor: User,
) -> ActionResponse:
    now = datetime.now(UTC)
    action = OperationalAction(
        district_code=body.district_code,
        settlement_code=body.settlement_code,
        alert_id=body.alert_id,
        action_type=body.action_type,
        title=body.title,
        description=body.description,
        status=ActionStatus.OPEN.value,
        version=1,
        assigned_to_user_id=body.assigned_to_user_id,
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
            notes="Operational action created.",
            evidence={},
            human_approval_confirmed=False,
            created_at=now,
        )
    )
    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="ops.action_created",
        resource_type="operational_action",
        resource_id=str(action.id),
        district_code=action.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={
            "settlement_code": action.settlement_code,
            "action_type": action.action_type,
            "title": action.title,
        },
    )
    created_evt = await enqueue_domain_event(
        session,
        event_type="operations.action_created",
        district_code=action.district_code,
        aggregate_type="operational_action",
        aggregate_id=str(action.id),
        severity=EventSeverity.WARNING,
        provenance=DataProvenance.VERIFIED,
        actor_user_id=actor.id,
        payload={
            "action_id": str(action.id),
            "settlement_code": action.settlement_code,
            "action_type": action.action_type,
            "status": action.status,
            "title": action.title,
        },
    )
    await session.commit()
    operational_broker.notify(action.district_code, created_evt.sequence_no)
    await session.refresh(action)
    return await to_action_response(session, action)


async def transition_operational_action(
    session: AsyncSession,
    *,
    action_id: uuid.UUID,
    body: ActionTransitionRequest,
    actor: User,
) -> ActionResponse:
    action = await session.get(OperationalAction, action_id)
    if action is None:
        raise AppError(
            code="action_not_found",
            message=f"Operational action '{action_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, action.district_code)

    # Check optimistic concurrency version first so stale writers get explicit conflict
    if action.version != body.expected_version:
        raise AppError(
            code="concurrent_update_conflict",
            message=(
                f"Action version conflict: expected {body.expected_version}, "
                f"current is {action.version}."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )

    target_status = body.to_status.value
    if target_status not in ALLOWED_TRANSITIONS.get(action.status, set()):
        raise AppError(
            code="invalid_status_transition",
            message=f"Transition '{action.status}' -> '{target_status}' is not permitted.",
            status_code=status.HTTP_409_CONFLICT,
        )

    if target_status in APPROVAL_REQUIRED_STATES:
        if actor.role_enum not in {UserRole.COMMANDER, UserRole.ADMIN}:
            raise AppError(
                code="insufficient_permissions",
                message=f"Transition to '{target_status}' requires commander or admin approval.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        if not body.human_approval_confirmed:
            raise AppError(
                code="human_approval_required",
                message=(
                    f"Explicit human_approval_confirmed=true is required for '{target_status}'."
                ),
                status_code=status.HTTP_400_BAD_REQUEST,
            )

    now = datetime.now(UTC)
    update_values: dict[str, Any] = {
        "status": target_status,
        "version": action.version + 1,
        "updated_at": now,
    }
    if target_status == ActionStatus.DISPATCHED.value:
        update_values["dispatch_approved_by_user_id"] = actor.id
    elif target_status == ActionStatus.CLOSED.value:
        update_values["closure_approved_by_user_id"] = actor.id
        update_values["closed_at"] = now

    # Atomic optimistic-lock UPDATE
    result = await session.execute(
        update(OperationalAction)
        .where(OperationalAction.id == action.id)
        .where(OperationalAction.version == body.expected_version)
        .values(**update_values)
    )
    if result.rowcount != 1:
        await session.rollback()
        raise AppError(
            code="concurrent_update_conflict",
            message="Concurrent modification detected; reload action and retry.",
            status_code=status.HTTP_409_CONFLICT,
        )

    previous_status = action.status
    session.add(
        ActionStatusHistory(
            action_id=action.id,
            from_status=previous_status,
            to_status=target_status,
            actor_user_id=actor.id,
            actor_role=actor.role_enum.value,
            notes=body.notes,
            evidence=body.evidence,
            human_approval_confirmed=body.human_approval_confirmed,
            created_at=now,
        )
    )
    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action=f"ops.action_{target_status}",
        resource_type="operational_action",
        resource_id=str(action.id),
        district_code=action.district_code,
        provenance=DataProvenance.VERIFIED,
        payload={
            "from_status": previous_status,
            "to_status": target_status,
            "new_version": body.expected_version + 1,
            "human_approval_confirmed": body.human_approval_confirmed,
        },
    )
    trans_evt = await enqueue_domain_event(
        session,
        event_type="operations.action_transitioned",
        district_code=action.district_code,
        aggregate_type="operational_action",
        aggregate_id=str(action.id),
        severity=(
            EventSeverity.HIGH
            if target_status == ActionStatus.DISPATCHED.value
            else EventSeverity.INFO
        ),
        provenance=DataProvenance.VERIFIED,
        actor_user_id=actor.id,
        payload={
            "action_id": str(action.id),
            "settlement_code": action.settlement_code,
            "from_status": previous_status,
            "to_status": target_status,
            "new_version": body.expected_version + 1,
            "human_approval_confirmed": body.human_approval_confirmed,
        },
    )
    await session.commit()
    operational_broker.notify(action.district_code, trans_evt.sequence_no)

    refreshed = await session.get(OperationalAction, action.id)
    assert refreshed is not None
    await session.refresh(refreshed)
    return await to_action_response(session, refreshed)
