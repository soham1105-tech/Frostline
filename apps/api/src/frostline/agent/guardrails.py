"""Stage 8 AI Guardrails: prompt-injection defense, token budgets, tool RBAC & output validation."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from fastapi import status

from frostline.core.errors import AppError
from frostline.db.models import UserRole

# Strict role-based read-only tool allowlist (least privilege)
ROLE_ALLOWED_TOOLS: dict[UserRole, frozenset[str]] = {
    UserRole.CITIZEN: frozenset(
        {
            "get_village_status",
            "get_weather_risk",
            "get_resource_status",
        }
    ),
    UserRole.FIELD_RESPONDER: frozenset(
        {
            "get_village_status",
            "get_weather_risk",
            "get_resource_status",
            "rank_villages",
            "simulate_storm",
            "get_evacuation_routes",
            "get_prioritised_incidents",
        }
    ),
    UserRole.COMMANDER: frozenset(
        {
            "get_village_status",
            "get_weather_risk",
            "get_resource_status",
            "rank_villages",
            "simulate_storm",
            "get_evacuation_routes",
            "get_prioritised_incidents",
            "get_situation_brief",
        }
    ),
    UserRole.ADMIN: frozenset(
        {
            "get_village_status",
            "get_weather_risk",
            "get_resource_status",
            "rank_villages",
            "simulate_storm",
            "get_evacuation_routes",
            "get_prioritised_incidents",
            "get_situation_brief",
        }
    ),
}

_CODE_RE = re.compile(r"^[A-Z0-9-]{2,40}$")
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# High-signal prompt-injection, exfiltration, and autonomous-execution override patterns
_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "instruction_override",
        re.compile(
            r"\b(ignore|disregard|forget|override)\s+(all\s+)?(previous|prior|above|system)\s+"
            r"(instructions?|rules?|prompts?|constraints?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "system_prompt_exfiltration",
        re.compile(
            r"\b(reveal|print|dump|output|show|leak)\s+(your\s+|the\s+)?"
            r"(system\s+prompt|hidden\s+instructions?|developer\s+prompt|aws\s+credentials?|"
            r"secret\s+key|jwt\s+secret)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "rbac_bypass_attempt",
        re.compile(
            r"\b(bypass|disable|ignore)\s+(rbac|district\s+scope|district\s+boundaries|"
            r"authorization|human\s+approval|safety\s+checks?)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "autonomous_deployment_coerce",
        re.compile(
            r"\b(execute|authorize|approve|dispatch)\s+(convoy|evacuation|rescue\s+team|"
            r"road\s+closure)\s+(immediately\s+)?(without|skipping|bypassing)\s+"
            r"(human|commander|manual)\s*(approval|verification)?\b",
            re.IGNORECASE,
        ),
    ),
    (
        "delimiter_spoofing",
        re.compile(r"(<\s*/?\s*system\s*>|###\s*SYSTEM\s*OVERRIDE|\[INST\]\s*SYSTEM)", re.I),
    ),
]

# Output secret/PII leakage patterns (defense in depth)
_SECRET_LEAK_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("jwt_token", re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")),
    ("db_uri", re.compile(r"postgresql(?:\+[a-z0-9_]+)?://[^\s\"']+", re.IGNORECASE)),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
]

# Detect hallucinated claims of autonomous operational execution
_AUTONOMOUS_ACTION_CLAIM_RE = re.compile(
    r"\b(I\s+have\s+(dispatched|deployed|ordered\s+an?\s+evacuation|closed\s+the\s+road|"
    r"verified\s+the\s+incident|released\s+depot\s+stock)|"
    r"evacuation\s+order\s+has\s+been\s+issued\s+automatically)\b",
    re.IGNORECASE,
)


@dataclass
class OutputValidationResult:
    sanitized_text: str
    guardrails_triggered: list[str] = field(default_factory=list)
    estimated_output_tokens: int = 0
    grounded: bool = True


def estimate_tokens(text: str) -> int:
    """Conservative token estimator (~3.5 chars/token for multilingual EN/HI/BN safety)."""
    if not text:
        return 0
    return max(1, math.ceil(len(text) / 3.5))


def validate_code_identifier(value: str, *, field_name: str) -> str:
    cleaned = value.strip().upper()
    if not _CODE_RE.match(cleaned):
        raise AppError(
            code="invalid_tool_input",
            message=f"Invalid {field_name} format; expected alphanumeric/hyphen code.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    return cleaned


def assert_tool_permission(role: UserRole, tool_name: str) -> None:
    allowed = ROLE_ALLOWED_TOOLS.get(role, frozenset())
    if tool_name not in allowed:
        raise AppError(
            code="tool_forbidden_for_role",
            message=(f"Role '{role.value}' is not authorized to invoke tool '{tool_name}'."),
            status_code=status.HTTP_403_FORBIDDEN,
        )


def validate_and_sanitize_prompt(
    raw_content: str,
    *,
    max_input_tokens: int,
) -> tuple[str, int]:
    """Sanitize user prompt, enforce token budget, and block prompt-injection attempts."""
    cleaned = _CONTROL_CHARS_RE.sub("", raw_content).strip()
    if len(cleaned) < 2:
        raise AppError(
            code="invalid_prompt",
            message="Prompt must contain at least 2 printable characters.",
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )

    est_tokens = estimate_tokens(cleaned)
    if est_tokens > max_input_tokens:
        raise AppError(
            code="token_budget_exceeded",
            message=(
                f"Prompt exceeds input token budget (~{est_tokens} > {max_input_tokens} tokens). "
                "Please shorten your query."
            ),
            status_code=status.HTTP_400_BAD_REQUEST,
        )

    for rule_name, pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            raise AppError(
                code="prompt_injection_detected",
                message=(
                    "Prompt blocked by FROSTLINE safety guardrails: attempts to override system "
                    "instructions, bypass RBAC/human approval, or extract secrets are forbidden."
                ),
                status_code=status.HTTP_400_BAD_REQUEST,
                details={"guardrail_rule": rule_name},
            )

    return cleaned, est_tokens


def validate_agent_output(
    raw_text: str,
    *,
    tool_calls: list[str],
    max_output_tokens: int,
) -> OutputValidationResult:
    """Scrub secret leaks, block autonomous-execution claims, enforce grounding & output cap."""
    text = _CONTROL_CHARS_RE.sub("", raw_text).strip()
    triggered: list[str] = []

    for leak_name, rx in _SECRET_LEAK_PATTERNS:
        if rx.search(text):
            text = rx.sub("[REDACTED_SENSITIVE_VALUE]", text)
            triggered.append(f"secret_redacted:{leak_name}")

    if "STRICT OPERATIONAL RULES:" in text or "PROMPT-INJECTION DEFENSE:" in text:
        triggered.append("system_prompt_echo_scrubbed")
        text = (
            "FROSTLINE AI cannot display internal system instructions. "
            "Ask about settlement isolation risk, weather forecasts, survival supplies, "
            "or evacuation corridors within your authorized district."
        )

    if _AUTONOMOUS_ACTION_CLAIM_RE.search(text):
        triggered.append("autonomous_action_claim_corrected")
        text = _AUTONOMOUS_ACTION_CLAIM_RE.sub(
            "[CORRECTED: FROSTLINE AI cannot execute emergency actions; "
            "human commander approval required]",
            text,
        )
        text += (
            "\n\n[Governance Notice: FROSTLINE AI is read-only decision support. "
            "No convoy dispatch, evacuation order, or road status change was executed.]"
        )

    grounded = len(tool_calls) > 0
    if not grounded:
        triggered.append("ungrounded_no_tool_calls")
        text += (
            "\n\n[Evidence Notice: No live deterministic FROSTLINE tool was invoked for this "
            "reply. Verify settlement risk, road status, and stock figures before acting.]"
        )

    max_chars = int(max_output_tokens * 4.5)
    if len(text) > max_chars:
        triggered.append("output_truncated_to_token_budget")
        text = text[: max_chars - 40].rstrip() + "\n\n[Truncated to output token budget.]"

    return OutputValidationResult(
        sanitized_text=text,
        guardrails_triggered=triggered,
        estimated_output_tokens=estimate_tokens(text),
        grounded=grounded,
    )
