"""Pydantic schemas for FROSTLINE AI Agent status, conversations, guardrails, and briefs."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from frostline.core.provenance import DataProvenance


class AgentStatusResponse(BaseModel):
    status: Literal["configured", "unconfigured", "unavailable"]
    sdk: str = "strands-agents"
    aws_region: str
    model_id: str
    credentials_present: bool
    reason: str | None = None
    available_tools: list[str]
    role_allowed_tools: list[str] = Field(default_factory=list)
    deterministic_fallback_available: bool = True
    token_budgets: dict[str, int] = Field(default_factory=dict)


class EvidenceRecord(BaseModel):
    tool_name: str
    provenance: DataProvenance
    source_ref: str
    timestamp: datetime
    confidence: float | None = None
    summary: str


class ConversationCreateRequest(BaseModel):
    district_code: str = Field(default="IN-HP-LS", min_length=2, max_length=32)
    title: str = Field(default="Winter Intelligence Session", min_length=2, max_length=200)


class ConversationSummaryResponse(BaseModel):
    id: uuid.UUID
    district_code: str
    title: str
    created_at: datetime
    updated_at: datetime


class AgentMessageRequest(BaseModel):
    content: str = Field(..., min_length=2, max_length=4000)
    language: Literal["en", "hi", "bn"] = Field(default="en")
    allow_deterministic_fallback: bool = Field(
        default=False,
        description=(
            "When true, gracefully return an explicitly labelled deterministic platform brief "
            "if Amazon Bedrock is unconfigured, throttled, or unreachable."
        ),
    )


class AgentMessageResponse(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    evidence: list[EvidenceRecord]
    tool_calls: list[str]
    model_id: str | None
    status: str
    provenance: DataProvenance
    generation_mode: Literal["bedrock_ai", "deterministic_fallback", "user_input"] = "bedrock_ai"
    fallback_reason: str | None = None
    guardrails_triggered: list[str] = Field(default_factory=list)
    requires_human_approval: bool = True
    created_at: datetime


class ConversationDetailResponse(ConversationSummaryResponse):
    messages: list[AgentMessageResponse]


class AgentTurnResponse(BaseModel):
    conversation_id: uuid.UUID
    user_message: AgentMessageResponse
    assistant_message: AgentMessageResponse


class SituationBriefRequest(BaseModel):
    focus_settlement_code: str | None = Field(default=None, min_length=2, max_length=40)
    language: Literal["en", "hi", "bn"] = Field(default="en")
    prefer_bedrock_narrative: bool = Field(default=True)


class GroundedStatement(BaseModel):
    category: Literal["verified_fact", "live_forecast", "deterministic_estimate", "missing_data"]
    provenance: DataProvenance
    source_ref: str
    statement: str


class SituationBriefResponse(BaseModel):
    district_code: str
    generated_at: datetime
    generation_mode: Literal["bedrock_ai", "deterministic_fallback"]
    model_id: str | None = None
    fallback_reason: str | None = None
    executive_summary: str
    facts_and_forecasts: list[GroundedStatement]
    deterministic_estimates: list[GroundedStatement]
    missing_or_stale_data: list[str]
    commander_recommendations: list[str]
    evidence: list[EvidenceRecord]
    guardrails_triggered: list[str] = Field(default_factory=list)
    requires_human_approval: bool = True
    advisory_notice: str
