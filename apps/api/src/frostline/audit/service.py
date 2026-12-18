"""SHA-256 hash-chained PostgreSQL audit ledger service.

Hash-chaining and verification pattern adapted from MIT-licensed
Hirakhyzer/disaster-response-intelligence-platform (ledger.py).
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import desc, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.core.provenance import DataProvenance
from frostline.db.models import AuditLedger

_AUDIT_CHAIN_LOCK_ID = 7742001


def compute_record_hash(
    *,
    event_id: uuid.UUID,
    actor_user_id: uuid.UUID | None,
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: str | None,
    district_code: str | None,
    provenance: str,
    payload: dict[str, Any],
    created_at: datetime,
    previous_hash: str | None,
) -> str:
    canonical = {
        "event_id": str(event_id),
        "actor_user_id": str(actor_user_id) if actor_user_id else None,
        "actor_role": actor_role,
        "action": action,
        "resource_type": resource_type,
        "resource_id": resource_id,
        "district_code": district_code,
        "provenance": provenance,
        "payload": payload,
        "created_at": created_at.astimezone(UTC).isoformat(),
        "previous_hash": previous_hash,
    }
    encoded = json.dumps(canonical, sort_keys=True, separators=(",", ":"), default=str).encode(
        "utf-8"
    )
    return hashlib.sha256(encoded).hexdigest()


async def append_audit_record(
    session: AsyncSession,
    *,
    actor_user_id: uuid.UUID | None,
    actor_role: str,
    action: str,
    resource_type: str,
    resource_id: str | None = None,
    district_code: str | None = None,
    provenance: DataProvenance = DataProvenance.VERIFIED,
    payload: dict[str, Any] | None = None,
) -> AuditLedger:
    """Append one hash-linked audit record safely serialized via PostgreSQL advisory lock."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(:lock_id)"),
        {"lock_id": _AUDIT_CHAIN_LOCK_ID},
    )

    latest_result = await session.execute(
        select(AuditLedger.record_hash).order_by(desc(AuditLedger.sequence_no)).limit(1)
    )
    previous_hash = latest_result.scalar_one_or_none()

    event_id = uuid.uuid4()
    created_at = datetime.now(UTC)
    normalized_payload = payload or {}

    record_hash = compute_record_hash(
        event_id=event_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        district_code=district_code,
        provenance=provenance.value,
        payload=normalized_payload,
        created_at=created_at,
        previous_hash=previous_hash,
    )

    entry = AuditLedger(
        event_id=event_id,
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        district_code=district_code,
        provenance=provenance.value,
        payload=normalized_payload,
        previous_hash=previous_hash,
        record_hash=record_hash,
        created_at=created_at,
    )
    session.add(entry)
    await session.flush()
    return entry


async def verify_audit_chain(session: AsyncSession) -> dict[str, Any]:
    """Verify full continuity and SHA-256 integrity across the audit ledger."""
    result = await session.execute(select(AuditLedger).order_by(AuditLedger.sequence_no.asc()))
    rows = result.scalars().all()

    previous_hash: str | None = None
    count = 0
    for row in rows:
        if row.previous_hash != previous_hash:
            return {
                "valid": False,
                "records": count,
                "final_hash": previous_hash,
                "failed_sequence_no": row.sequence_no,
                "reason": "previous hash mismatch",
            }
        expected = compute_record_hash(
            event_id=row.event_id,
            actor_user_id=row.actor_user_id,
            actor_role=row.actor_role,
            action=row.action,
            resource_type=row.resource_type,
            resource_id=row.resource_id,
            district_code=row.district_code,
            provenance=row.provenance,
            payload=row.payload,
            created_at=row.created_at,
            previous_hash=row.previous_hash,
        )
        if row.record_hash != expected:
            return {
                "valid": False,
                "records": count,
                "final_hash": previous_hash,
                "failed_sequence_no": row.sequence_no,
                "reason": "record hash mismatch",
            }
        previous_hash = row.record_hash
        count += 1

    return {
        "valid": True,
        "records": count,
        "final_hash": previous_hash,
        "failed_sequence_no": None,
        "reason": None,
    }
