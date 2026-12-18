# FROSTLINE — Security Assessment & Hardening Report

**Audit Scope:** Phases 1–7 (`apps/api`, `apps/web`, PostgreSQL/PostGIS schema, Strands/Bedrock AI layer, CI/CD).  
**Last Verified:** 2026-12-17

---

## 1. Controls Implemented & Verified by Automated Tests

| Security Domain | Control Implemented | Verification Evidence |
|---|---|---|
| **Password Storage** | Argon2id (`time_cost=2`, `memory_cost=65536`, `parallelism=2`) | `test_auth_and_refresh.py` |
| **Session & Token Security** | 15-min HS256 JWT access tokens + 48-byte SHA-256-hashed rotating refresh tokens with family-wide replay revocation | `test_login_refresh_rotation_and_replay_detection` |
| **RBAC & Privilege Escalation** | 4 canonical roles (`citizen`, `field_responder`, `commander`, `admin`); public registration always creates `citizen`; commander/admin human approval enforced for `dispatched` & `closed` actions | `test_rbac_and_idor.py`, `test_phase7_hardening_e2e.py` |
| **IDOR & Cross-District Isolation** | User profile guard (`user_id == actor.id` or `admin`), conversation owner guard, and `assert_district_scope` across geo, weather, isolation, resources, operations, community, and AI tools | `test_idor_user_profile_isolation`, `test_district_scope_guard_blocks_out_of_scope_responder`, `test_ai_tool_boundary_blocks_cross_district_prompt_escalation` |
| **Stored XSS Protection (Phase 7 Fix)** | Escaped all dynamic fields (`escapeHtml`) before injecting user-submitted report titles and geospatial attributes into Leaflet HTML popups & custom markers (`HimalayanMap.tsx`) | Code audit + frontend verification |
| **SQL Injection Prevention** | 100% parameterized SQLAlchemy ORM / bound `text()` parameters | Code audit across all routers/services |
| **Brute-Force & Flood Protection (Phase 7)** | Sliding-window rate limiters on `/auth/login`, `/auth/register`, `/auth/refresh`, `/community/reports`, and `/agent/*/messages` | `test_auth_login_rate_limiting_blocks_brute_force`, `test_agent_conversation_persistence_idor_streaming_rate_limit_and_audit` |
| **HTTP Security Headers (Phase 7)** | `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy`, `X-Request-ID`, `Cache-Control: no-store` on auth/agent/audit routes, `Strict-Transport-Security` in production | `test_security_headers_and_request_id_on_responses` |
| **Secret & Error Hygiene (Phase 7)** | Production startup fails fast on dev JWT/DB placeholders or `*` CORS; `/api/v1/ready` no longer exposes raw psycopg exception details; OpenAPI `/docs` disabled in `production` | `test_production_config_rejects_dev_secrets_and_wildcard_cors` |
| **AI Prompt Injection & Privacy** | Explicit Rule 7 prompt-injection boundary in system prompt; only 5 read-only deterministic tools bound to caller's `actor` + `district_code`; SHA-256 prompt hashes stored in `audit_ledger` (no raw PII in audit log); honest `503 agent_unconfigured` degradation without credentials | `test_agent_bedrock_strands.py`, `test_phase7_hardening_e2e.py` |
| **Tamper-Evident Audit Ledger** | PostgreSQL advisory-locked SHA-256 hash chain over every auth, operational, verification, and AI event + `/api/v1/audit/verify` | `test_audit_ledger_detects_tampering`, `test_complete_end_to_end_citizen_responder_commander_audit_workflow` |

---

## 2. Known Limitations & Residual Risks

1. **In-Memory Rate Limiter Scope:** Current sliding-window rate limiter (`core/rate_limit.py`) is in-process per container worker. If AWS App Runner scales beyond 1–2 instances under heavy load, pair it with **AWS WAF** rate-based rules at CloudFront/App Runner or back it with a shared store (e.g., ElastiCache Redis) without changing endpoint contracts.
2. **In-Memory Metrics Window:** `/api/v1/metrics` aggregates per-instance latency percentiles and scheduler status since process boot. For multi-instance aggregation and long-term retention, ship the structured JSON `frostline.http` logs to CloudWatch Logs Insights / Metric Filters.
3. **Browser Token Storage:** Web sessions are stored in `window.sessionStorage` (cleared on tab close, reducing persistence window vs. `localStorage`). For high-assurance government deployments, migrating refresh tokens to `HttpOnly; Secure; SameSite=Strict` cookies is a straightforward Phase 8 hardening option.
4. **Live Bedrock End-to-End Verification Pending AWS Credentials:** Local environments without AWS credentials verify honest `unconfigured` (`503`) handling, tool boundaries, streaming format, and rate limits. Live Amazon Bedrock Converse responses in `ap-south-1` must be smoke-tested once IAM credentials and model access are enabled.
5. **External Map Tiles When Offline:** Leaflet caches visited CARTO Voyager tiles via Workbox (`CacheFirst`, 24h), while unvisited zoom levels offline render vector GeoJSON roads and custom markers cleanly over the warm stone canvas without crashing.
