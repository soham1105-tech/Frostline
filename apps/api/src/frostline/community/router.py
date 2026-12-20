"""Citizen Community Network endpoints (idempotent reports, validation, verification, warnings)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import APIRouter, Depends, Header, Query, Request, Response, status
from sqlalchemy import desc, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, get_current_user, require_roles
from frostline.community.models import (
    CommunityMessage,
    CommunityReport,
    ReportCategory,
    ReportSeverity,
    ReportValidation,
    VerificationStatus,
)
from frostline.community.schemas import (
    AreaMessageCreateRequest,
    AreaMessageResponse,
    CitizenWarningItem,
    CitizenWarningsResponse,
    CommunityReportCreateRequest,
    CommunityReportResponse,
    DistrictCitizenSummary,
    ReportValidationRequest,
    ReportVerifyRequest,
)
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.core.rate_limit import enforce_rate_limit
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session
from frostline.events.broker import operational_broker
from frostline.events.models import EventSeverity
from frostline.events.publisher import enqueue_domain_event
from frostline.geospatial.models import MountainPass, OperationalStatus, Settlement
from frostline.operations.models import AlertStatus, OperationalAlert

router = APIRouter(prefix="/community", tags=["community"])


def _to_report_response(
    r: CommunityReport, *, idempotent_replay: bool = False
) -> CommunityReportResponse:
    return CommunityReportResponse(
        id=r.id,
        district_code=r.district_code,
        settlement_code=r.settlement_code,
        reporter_user_id=r.reporter_user_id,
        idempotency_key=r.idempotency_key,
        category=ReportCategory(r.category),
        severity=ReportSeverity(r.severity),
        title=r.title,
        description=r.description,
        latitude=r.latitude,
        longitude=r.longitude,
        verification_status=VerificationStatus(r.verification_status),
        provenance=DataProvenance(r.provenance),
        confirm_count=r.confirm_count,
        deny_count=r.deny_count,
        possible_duplicate_of_id=r.possible_duplicate_of_id,
        version=r.version,
        verified_by_user_id=r.verified_by_user_id,
        verified_at=r.verified_at,
        verification_notes=r.verification_notes,
        client_created_at=r.client_created_at,
        created_at=r.created_at,
        updated_at=r.updated_at,
        idempotent_replay=idempotent_replay,
    )


@router.post("/reports", response_model=CommunityReportResponse)
async def submit_community_report(
    request: Request,
    body: CommunityReportCreateRequest,
    response: Response,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CommunityReportResponse:
    settings = get_settings()
    enforce_rate_limit(
        request,
        scope="community_report",
        limit=settings.community_rate_limit_per_minute,
        window_seconds=60,
        subject=str(actor.id),
    )
    district = await session.get(District, body.district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{body.district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, district.code)

    if body.settlement_code:
        settlement = await session.get(Settlement, body.settlement_code)
        if settlement is None or settlement.district_code != district.code:
            raise AppError(
                code="settlement_not_found",
                message=f"Settlement '{body.settlement_code}' not found in '{district.code}'.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

    actor_id = actor.id
    resolved_key = (idempotency_key or str(uuid.uuid4())).strip()

    # Exact idempotent replay check (essential for offline PWA outbox retries)
    existing = (
        await session.execute(
            select(CommunityReport)
            .where(CommunityReport.reporter_user_id == actor_id)
            .where(CommunityReport.idempotency_key == resolved_key)
        )
    ).scalar_one_or_none()
    if existing is not None:
        response.status_code = status.HTTP_200_OK
        return _to_report_response(existing, idempotent_replay=True)

    # Spatial/temporal near-duplicate detection (within 2 km and 2 hours, same category)
    two_hours_ago = datetime.now(UTC) - timedelta(hours=2)
    dup_row = (
        await session.execute(
            text(
                """
                SELECT id FROM community_reports
                WHERE district_code = :district_code
                  AND category = :category
                  AND created_at >= :cutoff
                  AND verification_status != 'rejected'
                  AND ST_DWithin(
                      geom::geography,
                      ST_SetSRID(ST_MakePoint(:lon, :lat), 4326)::geography,
                      2000
                  )
                ORDER BY created_at ASC
                LIMIT 1
                """
            ),
            {
                "district_code": district.code,
                "category": body.category.value,
                "cutoff": two_hours_ago,
                "lat": body.latitude,
                "lon": body.longitude,
            },
        )
    ).first()
    possible_dup_id = dup_row[0] if dup_row else None

    now = datetime.now(UTC)
    report = CommunityReport(
        id=uuid.uuid4(),
        district_code=district.code,
        settlement_code=body.settlement_code,
        reporter_user_id=actor.id,
        idempotency_key=resolved_key,
        category=body.category.value,
        severity=body.severity.value,
        title=body.title.strip(),
        description=body.description.strip(),
        latitude=body.latitude,
        longitude=body.longitude,
        geom=f"SRID=4326;POINT({body.longitude} {body.latitude})",
        # Unverified citizen reports are NEVER treated as confirmed/verified incidents!
        verification_status=VerificationStatus.UNVERIFIED.value,
        provenance=DataProvenance.ESTIMATED.value,
        possible_duplicate_of_id=possible_dup_id,
        version=1,
        client_created_at=body.client_created_at,
        created_at=now,
        updated_at=now,
    )
    session.add(report)
    try:
        await session.flush()

        await append_audit_record(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role_enum.value,
            action="community.report_submitted",
            resource_type="community_report",
            resource_id=str(report.id),
            district_code=district.code,
            provenance=DataProvenance.ESTIMATED,
            payload={
                "category": report.category,
                "severity": report.severity,
                "settlement_code": report.settlement_code,
                "possible_duplicate": str(possible_dup_id) if possible_dup_id else None,
            },
        )
        sev_map = {
            "critical": EventSeverity.CRITICAL,
            "high": EventSeverity.HIGH,
            "medium": EventSeverity.WARNING,
            "low": EventSeverity.INFO,
        }
        outbox_evt = await enqueue_domain_event(
            session,
            event_type="emergency.report_submitted",
            district_code=district.code,
            aggregate_type="community_report",
            aggregate_id=str(report.id),
            severity=sev_map.get(report.severity, EventSeverity.WARNING),
            provenance=DataProvenance.ESTIMATED,
            correlation_id=getattr(request.state, "request_id", None),
            actor_user_id=actor.id,
            payload={
                "report_id": str(report.id),
                "settlement_code": report.settlement_code,
                "category": report.category,
                "severity": report.severity,
                "title": report.title,
                "verification_status": report.verification_status,
            },
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raced = (
            await session.execute(
                select(CommunityReport)
                .where(CommunityReport.reporter_user_id == actor_id)
                .where(CommunityReport.idempotency_key == resolved_key)
            )
        ).scalar_one_or_none()
        if raced is not None:
            response.status_code = status.HTTP_200_OK
            return _to_report_response(raced, idempotent_replay=True)
        raise

    operational_broker.notify(district.code, outbox_evt.sequence_no)
    await session.refresh(report)
    response.status_code = status.HTTP_201_CREATED
    return _to_report_response(report, idempotent_replay=False)


@router.get("/districts/{district_code}/reports", response_model=list[CommunityReportResponse])
async def list_district_reports(
    district_code: str,
    category: ReportCategory | None = Query(default=None),
    verification_status: VerificationStatus | None = Query(default=None),
    mine_only: bool = Query(default=False),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[CommunityReportResponse]:
    assert_district_scope(actor, district_code)
    stmt = (
        select(CommunityReport)
        .where(CommunityReport.district_code == district_code)
        .order_by(desc(CommunityReport.created_at))
    )
    if category:
        stmt = stmt.where(CommunityReport.category == category.value)
    if verification_status:
        stmt = stmt.where(CommunityReport.verification_status == verification_status.value)
    if mine_only:
        stmt = stmt.where(CommunityReport.reporter_user_id == actor.id)
    rows = (await session.execute(stmt.limit(100))).scalars().all()
    return [_to_report_response(r) for r in rows]


@router.post("/reports/{report_id}/validate", response_model=CommunityReportResponse)
async def validate_community_report(
    report_id: uuid.UUID,
    body: ReportValidationRequest,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CommunityReportResponse:
    report = await session.get(CommunityReport, report_id)
    if report is None:
        raise AppError(
            code="report_not_found",
            message=f"Community report '{report_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, report.district_code)
    if report.reporter_user_id == actor.id:
        raise AppError(
            code="self_validation_forbidden",
            message="Reporters cannot corroborate their own report.",
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    existing_vote = (
        await session.execute(
            select(ReportValidation)
            .where(ReportValidation.report_id == report.id)
            .where(ReportValidation.user_id == actor.id)
        )
    ).scalar_one_or_none()

    if existing_vote is None:
        session.add(
            ReportValidation(
                report_id=report.id,
                user_id=actor.id,
                vote=body.vote,
                note=body.note,
            )
        )
    else:
        existing_vote.vote = body.vote
        existing_vote.note = body.note

    await session.flush()

    votes = (
        await session.execute(
            select(ReportValidation).where(ReportValidation.report_id == report.id)
        )
    ).scalars().all()
    report.confirm_count = sum(1 for v in votes if v.vote == "confirm")
    report.deny_count = sum(1 for v in votes if v.vote == "deny")
    if (
        report.verification_status == VerificationStatus.UNVERIFIED.value
        and report.confirm_count >= 2
        and report.confirm_count > report.deny_count
    ):
        report.verification_status = VerificationStatus.COMMUNITY_CORROBORATED.value
    report.updated_at = datetime.now(UTC)

    await session.commit()
    await session.refresh(report)
    return _to_report_response(report)


@router.post("/reports/{report_id}/verify", response_model=CommunityReportResponse)
async def verify_community_report(
    report_id: uuid.UUID,
    body: ReportVerifyRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> CommunityReportResponse:
    report = await session.get(CommunityReport, report_id)
    if report is None:
        raise AppError(
            code="report_not_found",
            message=f"Community report '{report_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, report.district_code)

    if report.version != body.expected_version:
        raise AppError(
            code="concurrent_update_conflict",
            message=(
                f"Report version conflict: expected {body.expected_version}, "
                f"current is {report.version}."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )

    now = datetime.now(UTC)
    new_provenance = (
        DataProvenance.VERIFIED.value
        if body.verification_status == VerificationStatus.RESPONDER_VERIFIED.value
        else DataProvenance.ESTIMATED.value
    )
    res = await session.execute(
        update(CommunityReport)
        .where(CommunityReport.id == report.id)
        .where(CommunityReport.version == body.expected_version)
        .values(
            verification_status=body.verification_status,
            provenance=new_provenance,
            version=report.version + 1,
            verified_by_user_id=actor.id,
            verified_at=now,
            verification_notes=body.notes.strip(),
            updated_at=now,
        )
    )
    if res.rowcount != 1:
        await session.rollback()
        raise AppError(
            code="concurrent_update_conflict",
            message="Concurrent verification conflict detected.",
            status_code=status.HTTP_409_CONFLICT,
        )

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action=f"community.report_{body.verification_status}",
        resource_type="community_report",
        resource_id=str(report.id),
        district_code=report.district_code,
        provenance=DataProvenance(new_provenance),
        payload={"notes": body.notes.strip(), "new_version": body.expected_version + 1},
    )
    verify_evt = await enqueue_domain_event(
        session,
        event_type="emergency.report_verified",
        district_code=report.district_code,
        aggregate_type="community_report",
        aggregate_id=str(report.id),
        severity=(
            EventSeverity.HIGH
            if body.verification_status == VerificationStatus.RESPONDER_VERIFIED.value
            else EventSeverity.INFO
        ),
        provenance=DataProvenance(new_provenance),
        actor_user_id=actor.id,
        payload={
            "report_id": str(report.id),
            "settlement_code": report.settlement_code,
            "verification_status": body.verification_status,
            "new_version": body.expected_version + 1,
        },
    )
    await session.commit()
    operational_broker.notify(report.district_code, verify_evt.sequence_no)
    refreshed = await session.get(CommunityReport, report.id)
    assert refreshed is not None
    await session.refresh(refreshed)
    return _to_report_response(refreshed)


@router.get("/districts/{district_code}/warnings", response_model=CitizenWarningsResponse)
async def get_citizen_warnings(
    district_code: str,
    settlement_code: str | None = Query(default=None),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> CitizenWarningsResponse:
    """Plain-language citizen warnings from active operational alerts and verified pass closures."""
    assert_district_scope(actor, district_code)
    now = datetime.now(UTC)
    items: list[CitizenWarningItem] = []

    alert_stmt = (
        select(OperationalAlert)
        .where(OperationalAlert.district_code == district_code)
        .where(OperationalAlert.status != AlertStatus.RESOLVED.value)
        .order_by(desc(OperationalAlert.last_evaluated_at))
    )
    if settlement_code:
        alert_stmt = alert_stmt.where(OperationalAlert.settlement_code == settlement_code)
    alerts = (await session.execute(alert_stmt)).scalars().all()
    for a in alerts:
        items.append(
            CitizenWarningItem(
                id=str(a.id),
                kind="operational_alert",
                severity=a.severity,
                settlement_code=a.settlement_code,
                title=a.title,
                guidance=a.explanation,
                provenance=DataProvenance(a.provenance),
                updated_at=a.last_evaluated_at,
            )
        )

    closed_passes = (
        await session.execute(
            select(MountainPass)
            .where(MountainPass.district_code == district_code)
            .where(
                MountainPass.operational_status.in_(
                    [OperationalStatus.CLOSED.value, OperationalStatus.RESTRICTED.value]
                )
            )
        )
    ).scalars().all()
    for mp in closed_passes:
        is_closed = mp.operational_status == "closed"
        src = mp.status_source or "District Control Room"
        if "command update" in src.lower():
            src = "District Control Room"
        closed_msg = f"{mp.highway_ref} confirmed closed by {src}. Avoid travel on this route."
        caution_msg = f"{mp.highway_ref} has road restrictions ({src}). Travel only if needed."
        items.append(
            CitizenWarningItem(
                id=f"pass:{mp.code}",
                kind="road_pass_closure",
                severity="critical" if is_closed else "high",
                settlement_code=None,
                title=f"{mp.name} road is {'closed' if is_closed else 'under caution'}",
                guidance=closed_msg if is_closed else caution_msg,
                provenance=DataProvenance(mp.status_provenance or "verified"),
                updated_at=mp.status_updated_at or now,
            )
        )

    return CitizenWarningsResponse(
        district_code=district_code,
        generated_at=now,
        items=items,
    )


def _to_message_response(m: CommunityMessage) -> AreaMessageResponse:
    return AreaMessageResponse(
        id=m.id,
        district_code=m.district_code,
        settlement_code=m.settlement_code,
        sender_user_id=m.sender_user_id,
        sender_name=m.sender_name,
        sender_role=m.sender_role,
        recipient_user_id=m.recipient_user_id,
        message_text=m.message_text,
        created_at=m.created_at,
    )


@router.get(
    "/districts/{district_code}/citizens",
    response_model=list[DistrictCitizenSummary],
)
async def list_district_citizens(
    district_code: str,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> list[DistrictCitizenSummary]:
    """List citizens registered in this district so officers can reach out directly."""
    assert_district_scope(actor, district_code)
    citizens = (
        await session.execute(
            select(User)
            .where(User.district_code == district_code)
            .where(User.role == UserRole.CITIZEN.value)
            .where(User.is_active.is_(True))
            .order_by(User.full_name.asc())
        )
    ).scalars().all()
    if not citizens:
        return []

    rep_stats = (
        await session.execute(
            select(
                CommunityReport.reporter_user_id,
                func.count(CommunityReport.id),
            )
            .where(CommunityReport.district_code == district_code)
            .group_by(CommunityReport.reporter_user_id)
        )
    ).all()
    count_map = {uid: int(cnt) for uid, cnt in rep_stats}

    latest_reps = (
        await session.execute(
            select(CommunityReport.reporter_user_id, CommunityReport.settlement_code)
            .where(CommunityReport.district_code == district_code)
            .order_by(desc(CommunityReport.created_at))
        )
    ).all()
    last_village: dict[uuid.UUID, str | None] = {}
    for uid, s_code in latest_reps:
        if uid not in last_village and s_code:
            last_village[uid] = s_code

    return [
        DistrictCitizenSummary(
            id=c.id,
            full_name=c.full_name,
            email=c.email,
            district_code=c.district_code,
            last_settlement_code=last_village.get(c.id),
            reports_count=count_map.get(c.id, 0),
        )
        for c in citizens
    ]


@router.get(
    "/districts/{district_code}/messages",
    response_model=list[AreaMessageResponse],
)
async def list_area_messages(
    district_code: str,
    settlement_code: str | None = Query(default=None),
    citizen_user_id: uuid.UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=200),
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[AreaMessageResponse]:
    """List district/area messages scoped strictly by role and user ownership."""
    assert_district_scope(actor, district_code)
    stmt = select(CommunityMessage).where(CommunityMessage.district_code == district_code)
    if settlement_code:
        stmt = stmt.where(
            or_(
                CommunityMessage.settlement_code == settlement_code,
                CommunityMessage.settlement_code.is_(None),
            )
        )

    if actor.role_enum == UserRole.CITIZEN:
        # Citizens see officer broadcasts + direct messages to them + their own sent messages.
        # One citizen's message to officers is never leaked to other citizens.
        stmt = stmt.where(
            or_(
                (
                    CommunityMessage.recipient_user_id.is_(None)
                    & (CommunityMessage.sender_role != UserRole.CITIZEN.value)
                ),
                CommunityMessage.recipient_user_id == actor.id,
                CommunityMessage.sender_user_id == actor.id,
            )
        )
    elif citizen_user_id is not None:
        stmt = stmt.where(
            or_(
                CommunityMessage.recipient_user_id == citizen_user_id,
                CommunityMessage.sender_user_id == citizen_user_id,
            )
        )

    rows = (
        await session.execute(stmt.order_by(desc(CommunityMessage.created_at)).limit(limit))
    ).scalars().all()
    return [_to_message_response(r) for r in reversed(rows)]


@router.post(
    "/messages",
    response_model=AreaMessageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def send_area_message(
    request: Request,
    body: AreaMessageCreateRequest,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AreaMessageResponse:
    """Send a district/village broadcast or direct message between officers and citizens."""
    settings = get_settings()
    enforce_rate_limit(
        request,
        scope="community_message",
        limit=settings.community_rate_limit_per_minute,
        window_seconds=60,
        subject=str(actor.id),
    )
    district = await session.get(District, body.district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{body.district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, district.code)

    text_clean = body.message_text.strip()
    if not text_clean:
        raise AppError(
            code="empty_message",
            message="Please type a message before sending.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    recipient_id: uuid.UUID | None = body.recipient_user_id
    if actor.role_enum == UserRole.CITIZEN:
        # Citizens message district officers only (no arbitrary direct messaging others).
        recipient_id = None
    elif recipient_id is not None:
        target = await session.get(User, recipient_id)
        if target is None or target.district_code != district.code:
            raise AppError(
                code="recipient_not_found",
                message="Selected citizen was not found in this district.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

    if body.settlement_code:
        settlement = await session.get(Settlement, body.settlement_code)
        if settlement is None or settlement.district_code != district.code:
            raise AppError(
                code="settlement_not_found",
                message=f"Village '{body.settlement_code}' not found in '{district.code}'.",
                status_code=status.HTTP_404_NOT_FOUND,
            )

    now = datetime.now(UTC)
    msg = CommunityMessage(
        id=uuid.uuid4(),
        district_code=district.code,
        settlement_code=body.settlement_code,
        sender_user_id=actor.id,
        sender_name=actor.full_name,
        sender_role=actor.role_enum.value,
        recipient_user_id=recipient_id,
        message_text=text_clean,
        created_at=now,
    )
    session.add(msg)
    await session.flush()

    evt = await enqueue_domain_event(
        session,
        event_type="community.message_sent",
        district_code=district.code,
        aggregate_type="community_message",
        aggregate_id=str(msg.id),
        severity=EventSeverity.INFO,
        provenance=(
            DataProvenance.VERIFIED
            if actor.role_enum != UserRole.CITIZEN
            else DataProvenance.ESTIMATED
        ),
        payload={
            "message_id": str(msg.id),
            "sender_role": msg.sender_role,
            "settlement_code": msg.settlement_code,
            "is_direct": recipient_id is not None,
        },
    )
    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="community.message_sent",
        resource_type="community_message",
        resource_id=str(msg.id),
        district_code=district.code,
        provenance=(
            DataProvenance.VERIFIED
            if actor.role_enum != UserRole.CITIZEN
            else DataProvenance.ESTIMATED
        ),
        payload={
            "settlement_code": msg.settlement_code,
            "recipient_user_id": str(recipient_id) if recipient_id else None,
        },
    )
    await session.commit()
    operational_broker.notify(district.code, evt.sequence_no)
    await session.refresh(msg)
    return _to_message_response(msg)
