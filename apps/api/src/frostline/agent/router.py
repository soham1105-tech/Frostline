"""FROSTLINE AI Agent HTTP & SSE routes with guardrails, budgets, fallback, RBAC, and audit."""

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
from frostline.agent.fallback import (
    build_deterministic_situation_brief,
    format_fallback_chat_reply,
)
from frostline.agent.guardrails import (
    ROLE_ALLOWED_TOOLS,
    validate_agent_output,
    validate_and_sanitize_prompt,
    validate_code_identifier,
)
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
    SituationBriefRequest,
    SituationBriefResponse,
)
from frostline.agent.tools import AVAILABLE_TOOL_NAMES, FrostlineToolContext
from frostline.audit.service import append_audit_record
from frostline.auth.dependencies import assert_district_scope, get_current_user, require_roles
from frostline.core.config import get_settings
from frostline.core.errors import AppError
from frostline.core.metrics import metrics_registry
from frostline.core.provenance import DataProvenance
from frostline.core.telemetry import emit_cloudwatch_emf, get_tracer
from frostline.db.models import District, User, UserRole
from frostline.db.session import get_db_session

router = APIRouter(prefix="/agent", tags=["agent"])

_rate_buckets: dict[str, deque[float]] = defaultdict(deque)
_FALLBACK_ELIGIBLE_CODES = frozenset(
    {
        "agent_unconfigured",
        "agent_timeout",
        "bedrock_throttled",
        "bedrock_access_denied",
        "bedrock_unavailable",
        "agent_empty_response",
    }
)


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


def _to_message_response(
    msg: AgentMessage,
    *,
    generation_mode: str | None = None,
    fallback_reason: str | None = None,
    guardrails_triggered: list[str] | None = None,
) -> AgentMessageResponse:
    mode = generation_mode or (
        "user_input"
        if msg.role == "user"
        else ("deterministic_fallback" if msg.model_id is None else "bedrock_ai")
    )
    return AgentMessageResponse(
        id=msg.id,
        role=msg.role,  # type: ignore[arg-type]
        content=msg.content,
        evidence=[EvidenceRecord(**e) for e in msg.evidence],
        tool_calls=list(msg.tool_calls),
        model_id=msg.model_id,
        status=msg.status,
        provenance=DataProvenance(msg.provenance),
        generation_mode=mode,  # type: ignore[arg-type]
        fallback_reason=fallback_reason,
        guardrails_triggered=list(guardrails_triggered or []),
        requires_human_approval=True,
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
    allow_deterministic_fallback: bool = False,
) -> tuple[AgentMessage, AgentMessage, str, str | None, list[str]]:
    _enforce_rate_limit(actor.id)
    settings = get_settings()
    tracer = get_tracer("frostline.agent")
    prompt_hash = _hash_prompt(content)

    # 1. Input validation, token budget & prompt-injection defense (runs BEFORE Bedrock/creds)
    try:
        sanitized_prompt, est_in_tokens = validate_and_sanitize_prompt(
            content,
            max_input_tokens=settings.agent_max_input_tokens,
        )
    except AppError as exc:
        metrics_registry.record_agent_event(outcome="guardrail_blocked")
        await append_audit_record(
            session,
            actor_user_id=actor.id,
            actor_role=actor.role_enum.value,
            action="agent.prompt_guardrail_blocked",
            resource_type="agent_conversation",
            resource_id=str(conv.id),
            district_code=conv.district_code,
            provenance=DataProvenance.VERIFIED,
            payload={
                "prompt_sha256": prompt_hash,
                "error_code": exc.code,
                "details": exc.details,
            },
        )
        await session.commit()
        raise

    # 2. Check Bedrock availability (honest 503 unless deterministic fallback explicitly requested)
    creds_present = provider.has_aws_credentials(settings.aws_region)
    if not creds_present and not allow_deterministic_fallback:
        metrics_registry.record_agent_event(outcome="failure", input_tokens=est_in_tokens)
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
        content=sanitized_prompt,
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

    generation_mode = "bedrock_ai"
    fallback_reason: str | None = None
    guardrails_triggered: list[str] = []
    answer_text = ""
    model_used: str | None = settings.bedrock_model_id
    est_out_tokens = 0

    with tracer.start_as_current_span(
        "agent.turn",
        attributes={
            "frostline.district_code": conv.district_code,
            "frostline.actor_role": actor.role_enum.value,
            "frostline.language": language,
        },
    ):
        if not creds_present:
            fallback_reason = "agent_unconfigured"
            generation_mode = "deterministic_fallback"
            model_used = None
        else:
            try:
                raw_answer = await provider.invoke_strands_agent(
                    prompt=sanitized_prompt,
                    tool_ctx=tool_ctx,
                    model_id=settings.bedrock_model_id,
                    aws_region=settings.aws_region,
                    timeout_s=settings.agent_timeout_seconds,
                    language=language,
                )
                validated = validate_agent_output(
                    raw_answer,
                    tool_calls=tool_ctx.tool_calls,
                    max_output_tokens=settings.agent_max_output_tokens,
                )
                answer_text = validated.sanitized_text
                guardrails_triggered = validated.guardrails_triggered
                est_out_tokens = validated.estimated_output_tokens
            except AppError as exc:
                if allow_deterministic_fallback and exc.code in _FALLBACK_ELIGIBLE_CODES:
                    fallback_reason = exc.code
                    generation_mode = "deterministic_fallback"
                    model_used = None
                else:
                    outcome = (
                        "throttled"
                        if exc.code == "bedrock_throttled"
                        else "timeout"
                        if exc.code == "agent_timeout"
                        else "failure"
                    )
                    metrics_registry.record_agent_event(
                        outcome=outcome,
                        tool_calls=len(tool_ctx.tool_calls),
                        input_tokens=est_in_tokens,
                    )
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

        if generation_mode == "deterministic_fallback":
            brief = await build_deterministic_situation_brief(
                session,
                district_code=conv.district_code,
                fallback_reason=fallback_reason,
            )
            answer_text = format_fallback_chat_reply(brief)
            for ev in brief.evidence:
                tool_ctx.collected_evidence.append(ev)
                tool_ctx.tool_calls.append(ev.tool_name)
            est_out_tokens = max(1, len(answer_text) // 4)
            metrics_registry.record_agent_event(
                outcome="deterministic_fallback",
                tool_calls=len(tool_ctx.tool_calls),
                input_tokens=est_in_tokens,
                output_tokens=est_out_tokens,
            )
        else:
            metrics_registry.record_agent_event(
                outcome="bedrock_success",
                tool_calls=len(tool_ctx.tool_calls),
                input_tokens=est_in_tokens,
                output_tokens=est_out_tokens,
                output_guardrail_hits=len(guardrails_triggered),
            )

    emit_cloudwatch_emf(
        dimensions={"Environment": settings.frostline_env, "AgentMode": generation_mode},
        metrics={
            "AgentInvocations": (1.0, "Count"),
            "AgentToolCalls": (float(len(tool_ctx.tool_calls)), "Count"),
            "AgentEstimatedInputTokens": (float(est_in_tokens), "Count"),
            "AgentEstimatedOutputTokens": (float(est_out_tokens), "Count"),
        },
        properties={
            "district_code": conv.district_code,
            "fallback_reason": fallback_reason,
            "guardrails_triggered": guardrails_triggered,
        },
    )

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
        model_id=model_used,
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
        action=(
            "agent.deterministic_fallback_served"
            if generation_mode == "deterministic_fallback"
            else "agent.invocation_completed"
        ),
        resource_type="agent_conversation",
        resource_id=str(conv.id),
        district_code=conv.district_code,
        provenance=msg_provenance,
        payload={
            "prompt_sha256": prompt_hash,
            "model_id": model_used,
            "generation_mode": generation_mode,
            "fallback_reason": fallback_reason,
            "guardrails_triggered": guardrails_triggered,
            "tool_calls": tool_ctx.tool_calls,
            "evidence_refs": [ev.source_ref for ev in tool_ctx.collected_evidence],
            "estimated_input_tokens": est_in_tokens,
            "estimated_output_tokens": est_out_tokens,
            "outcome": "completed",
        },
    )
    await session.commit()
    await session.refresh(user_msg)
    await session.refresh(assistant_msg)
    return user_msg, assistant_msg, generation_mode, fallback_reason, guardrails_triggered


@router.get("/status", response_model=AgentStatusResponse)
async def get_agent_status(
    actor: User = Depends(get_current_user),
) -> AgentStatusResponse:
    settings = get_settings()
    creds_present = provider.has_aws_credentials(settings.aws_region)
    allowed = sorted(ROLE_ALLOWED_TOOLS.get(actor.role_enum, frozenset()))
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
        role_allowed_tools=allowed,
        deterministic_fallback_available=True,
        token_budgets={
            "max_input_tokens": settings.agent_max_input_tokens,
            "max_output_tokens": settings.agent_max_output_tokens,
            "max_tool_calls_per_turn": settings.agent_max_tool_calls_per_turn,
        },
    )


@router.post(
    "/districts/{district_code}/situation-brief",
    response_model=SituationBriefResponse,
)
async def generate_district_situation_brief(
    district_code: str,
    body: SituationBriefRequest,
    actor: User = Depends(
        require_roles(UserRole.FIELD_RESPONDER, UserRole.COMMANDER, UserRole.ADMIN)
    ),
    session: AsyncSession = Depends(get_db_session),
) -> SituationBriefResponse:
    """Generate an evidence-grounded situation brief (Bedrock AI + deterministic fallback)."""
    _enforce_rate_limit(actor.id)
    d_code = validate_code_identifier(district_code, field_name="district_code")
    assert_district_scope(actor, d_code)
    focus_code = (
        validate_code_identifier(body.focus_settlement_code, field_name="focus_settlement_code")
        if body.focus_settlement_code
        else None
    )

    settings = get_settings()
    brief = await build_deterministic_situation_brief(
        session,
        district_code=d_code,
        focus_settlement_code=focus_code,
        fallback_reason=None,
    )

    if not body.prefer_bedrock_narrative:
        brief.fallback_reason = "deterministic_mode_requested"
        metrics_registry.record_agent_event(
            outcome="deterministic_fallback", tool_calls=len(brief.evidence)
        )
    elif not provider.has_aws_credentials(settings.aws_region):
        brief.fallback_reason = "agent_unconfigured"
        metrics_registry.record_agent_event(
            outcome="deterministic_fallback", tool_calls=len(brief.evidence)
        )
    else:
        tool_ctx = FrostlineToolContext(session=session, actor=actor, district_code=d_code)
        synthesis_prompt = (
            f"Provide a concise 3-sentence commander situation briefing for district {d_code}"
            + (f" focusing on {focus_code}" if focus_code else "")
            + ". Call read-only FROSTLINE tools first, clearly separate verified facts from "
            "deterministic estimates, note any missing/stale feeds, and remind that human "
            "approval is required for every operational action."
        )
        try:
            raw_summary = await provider.invoke_strands_agent(
                prompt=synthesis_prompt,
                tool_ctx=tool_ctx,
                model_id=settings.bedrock_model_id,
                aws_region=settings.aws_region,
                timeout_s=settings.agent_timeout_seconds,
                language=body.language,
            )
            validated = validate_agent_output(
                raw_summary,
                tool_calls=tool_ctx.tool_calls or ["get_situation_brief"],
                max_output_tokens=settings.agent_max_output_tokens,
            )
            brief.generation_mode = "bedrock_ai"
            brief.model_id = settings.bedrock_model_id
            brief.executive_summary = validated.sanitized_text
            brief.guardrails_triggered = validated.guardrails_triggered
            if tool_ctx.collected_evidence:
                brief.evidence.extend(tool_ctx.collected_evidence)
            metrics_registry.record_agent_event(
                outcome="bedrock_success",
                tool_calls=len(tool_ctx.tool_calls),
                output_tokens=validated.estimated_output_tokens,
                output_guardrail_hits=len(validated.guardrails_triggered),
            )
        except AppError as exc:
            brief.generation_mode = "deterministic_fallback"
            brief.model_id = None
            brief.fallback_reason = exc.code
            metrics_registry.record_agent_event(
                outcome="deterministic_fallback", tool_calls=len(brief.evidence)
            )

    await append_audit_record(
        session,
        actor_user_id=actor.id,
        actor_role=actor.role_enum.value,
        action="agent.situation_brief_generated",
        resource_type="district",
        resource_id=d_code,
        district_code=d_code,
        provenance=DataProvenance.ESTIMATED,
        payload={
            "generation_mode": brief.generation_mode,
            "model_id": brief.model_id,
            "fallback_reason": brief.fallback_reason,
            "focus_settlement_code": focus_code,
            "guardrails_triggered": brief.guardrails_triggered,
            "evidence_count": len(brief.evidence),
        },
    )
    await session.commit()
    return brief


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
        (
            await session.execute(
                select(AgentMessage)
                .where(AgentMessage.conversation_id == conv.id)
                .order_by(AgentMessage.created_at.asc())
            )
        )
        .scalars()
        .all()
    )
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
    (
        user_msg,
        assistant_msg,
        gen_mode,
        fallback_reason,
        guardrails,
    ) = await _execute_agent_turn(
        session,
        conv,
        actor,
        body.content,
        language=body.language,
        allow_deterministic_fallback=body.allow_deterministic_fallback,
    )
    return AgentTurnResponse(
        conversation_id=conv.id,
        user_message=_to_message_response(user_msg),
        assistant_message=_to_message_response(
            assistant_msg,
            generation_mode=gen_mode,
            fallback_reason=fallback_reason,
            guardrails_triggered=guardrails,
        ),
    )


@router.post("/conversations/{conversation_id}/stream")
async def stream_agent_message(
    conversation_id: uuid.UUID,
    body: AgentMessageRequest,
    actor: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    conv = await _load_owned_conversation(session, conversation_id, actor)
    (
        _,
        assistant_msg,
        gen_mode,
        fallback_reason,
        guardrails,
    ) = await _execute_agent_turn(
        session,
        conv,
        actor,
        body.content,
        language=body.language,
        allow_deterministic_fallback=body.allow_deterministic_fallback,
    )
    reply_dto = _to_message_response(
        assistant_msg,
        generation_mode=gen_mode,
        fallback_reason=fallback_reason,
        guardrails_triggered=guardrails,
    )

    async def _sse_events() -> AsyncGenerator[str, None]:
        for ev in reply_dto.evidence:
            yield f"event: evidence\ndata: {json.dumps(ev.model_dump(mode='json'))}\n\n"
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
