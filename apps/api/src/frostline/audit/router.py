"""Audit ledger HTTP endpoints (commander/admin restricted)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.audit.schemas import (
    AuditEntriesListResponse,
    AuditEntryResponse,
    AuditVerificationResponse,
)
from frostline.audit.service import verify_audit_chain
from frostline.auth.dependencies import require_roles
from frostline.core.provenance import DataProvenance
from frostline.db.models import AuditLedger, User, UserRole
from frostline.db.session import get_db_session

router = APIRouter(prefix="/audit", tags=["audit"])


@router.get("/entries", response_model=AuditEntriesListResponse)
async def list_audit_entries(
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_roles(UserRole.COMMANDER, UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> AuditEntriesListResponse:
    total = (await session.execute(select(func.count(AuditLedger.sequence_no)))).scalar_one()
    result = await session.execute(
        select(AuditLedger)
        .order_by(AuditLedger.sequence_no.asc())
        .offset(offset)
        .limit(limit)
    )
    rows = result.scalars().all()
    items = [
        AuditEntryResponse(
            sequence_no=row.sequence_no,
            event_id=row.event_id,
            actor_user_id=row.actor_user_id,
            actor_role=row.actor_role,
            action=row.action,
            resource_type=row.resource_type,
            resource_id=row.resource_id,
            district_code=row.district_code,
            provenance=DataProvenance(row.provenance),
            payload=row.payload,
            previous_hash=row.previous_hash,
            record_hash=row.record_hash,
            created_at=row.created_at,
        )
        for row in rows
    ]
    return AuditEntriesListResponse(items=items, total=total)


@router.get("/verify", response_model=AuditVerificationResponse)
async def verify_audit_ledger(
    _: User = Depends(require_roles(UserRole.COMMANDER, UserRole.ADMIN)),
    session: AsyncSession = Depends(get_db_session),
) -> AuditVerificationResponse:
    verification = await verify_audit_chain(session)
    return AuditVerificationResponse(**verification)
