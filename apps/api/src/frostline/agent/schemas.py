"""Pydantic schemas for FROSTLINE AI Agent status, conversations, messages, and evidence."""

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


class AgentMessageResponse(BaseModel):
    id: uuid.UUID
    role: Literal["user", "assistant"]
    content: str
    evidence: list[EvidenceRecord]
    tool_calls: list[str]
    model_id: str | None
    status: str
    provenance: DataProvenance
    created_at: datetime


class ConversationDetailResponse(ConversationSummaryResponse):
    messages: list[AgentMessageResponse]


class AgentTurnResponse(BaseModel):
    conversation_id: uuid.UUID
    user_message: AgentMessageResponse
    assistant_message: AgentMessageResponse
