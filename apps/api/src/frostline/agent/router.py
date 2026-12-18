"""FROSTLINE AI Agent HTTP & SSE streaming routes with rate limiting, IDOR, and audit."""

from __future__ import annotations

import hashlib
import json
import time
import uuid
from collections import defaultdict, deque
from collections.abc import AsyncGenerator
from datetime import UTC, datetime

from fastapi import APIRouter, Depends, status
from fastapi.responses import StreamingResponse
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from frostline.agent import provider
from frostline.agent.models import AgentConversation, AgentMessage
from frostline.agent.schemas import (
    AgentMessageRequest,
    AgentMessageResponse,
    AgentStatusResponse,
    AgentTurnResponse,
    ConversationCreateRequest,
    ConversationDetailResponse,
    ConversationSummaryResponse,
    EvidenceRecord,
)
from frostline.agent.tools import AVAILABLE_TOOL_NAMES, FrostlineToolContext
from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, get_current_user
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.provenance import DataProvenance
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session

router = APIRouter(prefix="/agent", tags=["agent"])

_rate_buckets: dict[str, deque[float]] = defaultdict(deque)


def _enforce_rate_limit(user_id: uuid.UUID) -> None:
    settings = get_settings()
    limit = max(1, settings.agent_rate_limit_per_minute)
    now = time.monotonic()
    bucket = _rate_buckets[str(user_id)]
    while bucket and (now - bucket[0]) > 60.0:
        bucket.popleft()
    if len(bucket) >= limit:
        raise AppError(
            code="rate_limit_exceeded",
            message=f"Agent rate limit exceeded ({limit} requests/minute).",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    bucket.append(now)


def _hash_prompt(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _to_message_response(msg: AgentMessage) -> AgentMessageResponse:
    return AgentMessageResponse(
        id=msg.id,
        role=msg.role,  # type: ignore[arg-type]
        content=msg.content,
        evidence=[EvidenceRecord(**e) for e in msg.evidence],
        tool_calls=list(msg.tool_calls),
        model_id=msg.model_id,
        status=msg.status,
        provenance=DataProvenance(msg.provenance),
        created_at=msg.created_at,
    )


async def _load_owned_conversation(
    session: AsyncSession, conversation_id: uuid.UUID, actor: User
) -> AgentConversation:
    conv = await session.get(AgentConversation, conversation_id)
    if conv is None:
        raise AppError(
            code="conversation_not_found",
            message=f"Conversation '{conversation_id}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    if actor.role_enum != UserRole.ADMIN and conv.user_id != actor.id:
        raise AppError(
            code="forbidden_conversation_access",
            message="You are not authorized to access this conversation.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    assert_district_scope(actor, conv.district_code)
    return conv


async def _execute_agent_turn(
    session: AsyncSession,
    conv: AgentConversation,
    actor: User,
    content: str,
    language: str = "en",
) -> tuple[AgentMessage, AgentMessage]:
    _enforce_rate_limit(actor.id)
    settings = get_settings()
    prompt_hash = _hash_prompt(content)

    if not provider.has_aws_credentials(settings.aws_region):
        await append_audit_record(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role_enum.value,
            action="agent.invocation_blocked_unconfigured",
            resource_type="agent_conversation",
            resource_id=str(conv.id),
            district_code=conv.district_code,
            provenance=DataProvenance.VERIFIED,
            payload={
                "prompt_sha256": prompt_hash,
                "model_id": settings.bedrock_model_id,
                "language": language,
                "outcome": "unconfigured",
            },
        )
        await session.commit()
        raise AppError(
            code="agent_unconfigured",
            message=(
                "Amazon Bedrock credentials are not configured. "
                "FROSTLINE AI does not generate fake fallback answers."
            ),
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        )

    now = datetime.now(UTC)
    user_msg = AgentMessage(
        conversation_id=conv.id,
        role="user",
        content=content,
        evidence=[],
        tool_calls=[],
        model_id=None,
        status="completed",
        provenance=DataProvenance.VERIFIED.value,
        created_at=now,
    )
    session.add(user_msg)
    await session.flush()

    tool_ctx = FrostlineToolContext(
        session=session,
        actor=actor,
        district_code=conv.district_code,
    )

    try:
        answer_text = await provider.invoke_strands_agent(
            prompt=content,
            tool_ctx=tool_ctx,
            model_id=settings.bedrock_model_id,
            aws_region=settings.aws_region,
            timeout_s=settings.agent_timeout_seconds,
            language=language,
        )
    except AppError as exc:
        await append_audit_record(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role_enum.value,
            action="agent.invocation_failed",
            resource_type="agent_conversation",
            resource_id=str(conv.id),
            district_code=conv.district_code,
            provenance=DataProvenance.VERIFIED,
            payload={
                "prompt_sha256": prompt_hash,
                "error_code": exc.code,
                "tool_calls": tool_ctx.tool_calls,
            },
        )
        await session.commit()
        raise

    has_synthetic = any(
        ev.provenance == DataProvenance.SYNTHETIC for ev in tool_ctx.collected_evidence
    )
    msg_provenance = DataProvenance.SYNTHETIC if has_synthetic else DataProvenance.ESTIMATED
    reply_ts = datetime.now(UTC)
    assistant_msg = AgentMessage(
        conversation_id=conv.id,
        role="assistant",
        content=answer_text,
        evidence=[ev.model_dump(mode="json") for ev in tool_ctx.collected_evidence],
        tool_calls=list(tool_ctx.tool_calls),
        model_id=settings.bedrock_model_id,
        status="completed",
        provenance=msg_provenance.value,
        created_at=reply_ts,
    )
    conv.updated_at = reply_ts
    session.add(assistant_msg)
    await session.flush()

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="agent.invocation_completed",
        resource_type="agent_conversation",
        resource_id=str(conv.id),
        district_code=conv.district_code,
        provenance=msg_provenance,
        payload={
            "prompt_sha256": prompt_hash,
            "model_id": settings.bedrock_model_id,
            "tool_calls": tool_ctx.tool_calls,
            "evidence_refs": [ev.source_ref for ev in tool_ctx.collected_evidence],
            "outcome": "completed",
        },
    )
    await session.commit()
    await session.refresh(user_msg)
    await session.refresh(assistant_msg)
    return user_msg, assistant_msg


@router.get("/status", response_model=AgentStatusResponse)
async def get_agent_status(
    _: User = Depends(get_current_user),
) -> AgentStatusResponse:
    settings = get_settings()
    creds_present = provider.has_aws_credentials(settings.aws_region)
    return AgentStatusResponse(
        status="configured" if creds_present else "unconfigured",
        sdk="strands-agents",
        aws_region=settings.aws_region,
        model_id=settings.bedrock_model_id,
        credentials_present=creds_present,
        reason=(
            None
            if creds_present
            else "AWS credentials not found in standard boto3 credential chain."
        ),
        available_tools=AVAILABLE_TOOL_NAMES,
    )


@router.post(
    "/conversations",
    response_model=ConversationSummaryResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_conversation(
    body: ConversationCreateRequest,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ConversationSummaryResponse:
    district = await session.get(District, body.district_code)
    if district is None:
        raise AppError(
            code="district_not_found",
            message=f"District '{body.district_code}' not found.",
            status_code=status.HTTP_404_NOT_FOUND,
        )
    assert_district_scope(actor, district.code)

    now = datetime.now(UTC)
    conv = AgentConversation(
        user_id=actor.id,
        district_code=district.code,
        title=body.title.strip(),
        created_at=now,
        updated_at=now,
    )
    session.add(conv)
    await session.commit()
    await session.refresh(conv)
    return ConversationSummaryResponse(
        id=conv.id,
        district_code=conv.district_code,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
    )


@router.get("/conversations", response_model=list[ConversationSummaryResponse])
async def list_conversations(
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> list[ConversationSummaryResponse]:
    stmt = select(AgentConversation).order_by(desc(AgentConversation.updated_at))
    if actor.role_enum != UserRole.ADMIN:
        stmt = stmt.where(AgentConversation.user_id == actor.id)
    rows = (await session.execute(stmt)).scalars().all()
    return [
        ConversationSummaryResponse(
            id=c.id,
            district_code=c.district_code,
            title=c.title,
            created_at=c.created_at,
            updated_at=c.updated_at,
        )
        for c in rows
    ]


@router.get("/conversations/{conversation_id}", response_model=ConversationDetailResponse)
async def get_conversation(
    conversation_id: uuid.UUID,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ConversationDetailResponse:
    conv = await _load_owned_conversation(session, conversation_id, actor)
    msgs = (
        await session.execute(
            select(AgentMessage)
            .where(AgentMessage.conversation_id == conv.id)
            .order_by(AgentMessage.created_at.asc())
        )
    ).scalars().all()
    return ConversationDetailResponse(
        id=conv.id,
        district_code=conv.district_code,
        title=conv.title,
        created_at=conv.created_at,
        updated_at=conv.updated_at,
        messages=[_to_message_response(m) for m in msgs],
    )


@router.post("/conversations/{conversation_id}/messages", response_model=AgentTurnResponse)
async def post_agent_message(
    conversation_id: uuid.UUID,
    body: AgentMessageRequest,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> AgentTurnResponse:
    conv = await _load_owned_conversation(session, conversation_id, actor)
    user_msg, assistant_msg = await _execute_agent_turn(
        session, conv, actor, body.content, language=body.language
    )
    return AgentTurnResponse(
        conversation_id=conv.id,
        user_message=_to_message_response(user_msg),
        assistant_message=_to_message_response(assistant_msg),
    )


@router.post("/conversations/{conversation_id}/stream")
async def stream_agent_message(
    conversation_id: uuid.UUID,
    body: AgentMessageRequest,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    conv = await _load_owned_conversation(session, conversation_id, actor)
    _, assistant_msg = await _execute_agent_turn(
        session, conv, actor, body.content, language=body.language
    )
    reply_dto = _to_message_response(assistant_msg)

    async def _sse_events() -> AsyncGenerator[str, None]:
        for ev in reply_dto.evidence:
            yield f"event: evidence\ndata: {json.dumps(ev.model_dump(mode='json'))}\n\n"
        # Stream text in clean chunks for incremental UI rendering
        chunk_size = 80
        text_body = reply_dto.content
        for idx in range(0, len(text_body), chunk_size):
            chunk = text_body[idx : idx + chunk_size]
            yield f"event: delta\ndata: {json.dumps({'text': chunk})}\n\n"
        yield f"event: done\ndata: {json.dumps(reply_dto.model_dump(mode='json'))}\n\n"

    return StreamingResponse(
        _sse_events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
