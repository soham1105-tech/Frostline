# FROSTLINE — Stage 8 AI Agent & Amazon Bedrock Security & Reliability Architecture

> **Honest Live Verification Status:** All Strands Agents orchestration, BedrockModel adapter retry/timeout logic, role-scoped tool RBAC, prompt-injection & output guardrails, token budgets, telemetry, and deterministic fallbacks are **fully implemented and verified via automated tests**. Live end-to-end Amazon Bedrock invocation in `ap-south-1` has **not yet been executed** because AWS account credentials are not attached to this local environment.

---

## 1. Safety & Governance Boundaries

1. **Deterministic Core Never Depends on AI:** Isolation risk scoring, survival resource depletion, PostGIS blocked-road detection, NetworkX evacuation routing, P0–P3 emergency prioritisation, and multi-depot resource allocation execute deterministically on PostgreSQL/PostGIS with zero internet, AWS, or Bedrock dependency.
2. **Strict Human Approval Mandatory:** FROSTLINE AI exposes strictly **read-only** tools. No agent tool can verify an incident, modify road/pass statuses, alter inventory, or dispatch rescue units. Output validation intercepts and corrects any hallucinated autonomous-execution claims.
3. **Provenance Separation:** Every response and structured situation brief separates `verified` operational records, `live` Open-Meteo model forecasts (never ground sensors), `estimated` deterministic scores, `synthetic` Digital Twin scenarios, and explicit `missing_or_stale_data`.

---

## 2. Role-Based Read-Only Tool Permission Matrix (`agent/guardrails.py` & `agent/tools.py`)

| Tool | Citizen | Field Responder | Commander / Admin | Scope & Validation |
|---|:---:|:---:|:---:|---|
| `get_village_status` | Allowed | Allowed | Allowed | District RBAC + regex `^[A-Z0-9-]{2,40}$` |
| `get_weather_risk` | Allowed | Allowed | Allowed | District RBAC + Open-Meteo freshness |
| `get_resource_status` | Allowed | Allowed | Allowed | District RBAC + Sphere burn rates |
| `rank_villages` | Forbidden | Allowed | Allowed | District RBAC + bounded limit (`1..50`) |
| `get_evacuation_routes` | Forbidden | Allowed | Allowed | District RBAC + NetworkX detour planner |
| `get_prioritised_incidents` | Forbidden | Allowed | Allowed | District RBAC + P0–P3 queue |
| `simulate_storm` | Forbidden | Allowed | Allowed | District RBAC + strictly `synthetic`, zero DB writes |
| `get_situation_brief` | Forbidden | Forbidden | Allowed | District RBAC + commander facts vs. estimates brief |

Strands Agents binds **only** the subset authorized for `actor.role_enum`, enforces a per-turn tool-call budget (`FROSTLINE_AGENT_MAX_TOOL_CALLS_PER_TURN=8`), and re-checks role & district scope inside every tool function.

---

## 3. Defense-in-Depth Guardrails (`agent/guardrails.py`)

- **Input Guardrails (`validate_and_sanitize_prompt`):**
  - Strips control characters, enforces `FROSTLINE_AGENT_MAX_INPUT_TOKENS` (default `1200`), and blocks prompt-injection / jailbreak / secret-exfiltration / autonomous-dispatch coercion attempts (`400 prompt_injection_detected` + audited `agent.prompt_guardrail_blocked` with prompt SHA-256 only).
- **Output Guardrails (`validate_agent_output`):**
  - Redacts accidental AWS keys (`AKIA...`), JWTs, PostgreSQL URIs, and private keys.
  - Scrubs system-prompt echoes.
  - Intercepts hallucinated autonomous-action claims and appends a mandatory Governance Notice.
  - Detects zero-tool ungrounded responses and appends an explicit Evidence Notice.
  - Enforces `FROSTLINE_AGENT_MAX_OUTPUT_TOKENS` (default `1024`) both at `BedrockModel(max_tokens=..., temperature=0.1)` and post-response.

---

## 4. Resilience, Retries, Token Budgets & Honest Fallback (`agent/provider.py`, `agent/fallback.py`)

- **Retries & Timeouts:** Bounded exponential backoff + jitter (`FROSTLINE_AGENT_MAX_RETRIES=2`, `FROSTLINE_AGENT_RETRY_BASE_DELAY_SECONDS=0.5`) strictly on transient Bedrock failures (`ThrottlingException`, `TooManyRequestsException`, `ServiceUnavailableException`, `ModelTimeoutException`, `InternalServerException`, `BotoCoreError`), under a single per-turn deadline (`FROSTLINE_AGENT_TIMEOUT_SECONDS=45`). Non-retryable errors (`AccessDeniedException`, missing credentials) fail immediately.
- **Graceful Fallback:**
  - `POST /api/v1/agent/districts/{code}/situation-brief` always computes verified facts, estimates, missing data, and recommendations deterministically; when Bedrock is unconfigured, throttled, timed out, or unavailable, it degrades cleanly with `generation_mode: "deterministic_fallback"` and explicit `fallback_reason`.
  - `POST /api/v1/agent/conversations/{id}/messages` preserves strict `503 agent_unconfigured` by default (never silently pretending to be Bedrock), while supporting explicit `allow_deterministic_fallback: true`.

---

## 5. Observability & Auditability

- **Audit Ledger (`audit_ledger`):** Hashes user prompts (`prompt_sha256` — raw prompt never stored in audit payload), logs `generation_mode`, `fallback_reason`, `guardrails_triggered`, `tool_calls`, `evidence_refs`, and estimated token counts.
- **Metrics & Tracing:** `GET /api/v1/metrics` (`agent` block) + CloudWatch EMF (`FROSTLINE/Agent`) + OpenTelemetry span `agent.turn` track invocations, Bedrock successes, deterministic fallbacks, guardrail blocks, retries, throttles, timeouts, tool calls, and estimated token usage.
