# FROSTLINE — Security Assessment & Hardening Report

**Audit Scope:** Phases 1–7 + Stages 1–6 (`apps/api`, `apps/web`, `infra/aws-cdk`, PostgreSQL/PostGIS, Event Outbox, S3 Evidence Storage, Strands/Bedrock AI, Dockerfiles, GitHub Actions CI/CD).  
**Last Verified:** 2026-12-19

---

## 1. Stage 4 Security Audit Findings & Remediations

| ID | Severity | Vulnerability / Gap | File(s) | Status & Fix |
|---|---|---|---|---|
| **SEC-01** | **HIGH** | Unhandled exceptions lacked a catch-all safe JSON handler; `RequestValidationError` could echo raw password/token `input` values in `details`; error payloads lacked `request_id`/`trace_id`. | `apps/api/src/frostline/core/errors.py` | **Fixed & Tested.** Added catch-all `Exception` handler returning `500 internal_server_error` without stack traces; scrubbed sensitive keys from validation `details`; attached `request_id` and `trace_id` to all error responses. |
| **SEC-02** | **HIGH** | Rate limiter unconditionally trusted the leftmost `X-Forwarded-For` IP, allowing unauthenticated attackers to bypass `/auth/login` brute-force limits by rotating headers; unbounded IP dictionary risked memory growth. | `apps/api/src/frostline/core/rate_limit.py` | **Fixed & Tested.** Added `FROSTLINE_TRUSTED_PROXY_HOPS` (default `0` = direct peer socket IP; `>0` extracts rightmost trusted proxy hop) and stale-bucket eviction (`_MAX_TRACKED_KEYS=5000`). |
| **SEC-03** | **MEDIUM** | `Permissions-Policy` blocked `camera=()` and `microphone=()` (conflicting with Snap-Report and Voice Input); API responses lacked `Content-Security-Policy`; `/metrics` and `/visual` lacked `Cache-Control: no-store`. | `apps/api/src/frostline/core/middleware.py` | **Fixed & Tested.** Set `Permissions-Policy: geolocation=(self), camera=(self), microphone=(self)`, added `Content-Security-Policy: default-src 'none'; frame-ancestors 'none'` on API routes, and enforced `Cache-Control: no-store` on auth/agent/audit/metrics/visual paths. |
| **SEC-04** | **HIGH** | Structured JSON logs dropped `extra` telemetry and lacked secret-key redaction (`password`, `authorization`, `token`). | `apps/api/src/frostline/core/logging.py` | **Fixed & Tested.** Implemented `ContextVar`-backed JSON formatter with recursive sensitive-key redaction (`[REDACTED]`). |
| **SEC-05** | **HIGH** | `pip-audit` detected 42 known vulnerabilities in `pillow==12.3.0` (used to decode untrusted citizen visual incident uploads); `pyproject.toml` capped `pillow<13.0.0`. | `apps/api/pyproject.toml`, `apps/api/uv.lock` | **Fixed & Verified.** Upgraded `pillow` to `13.0.0`; re-ran `uvx pip-audit` against frozen production requirements → **0 known vulnerabilities**. |
| **SEC-06** | **MEDIUM** | Legacy `docker/Dockerfile.api` ran as `root` with unpinned `uv`; Stage 5 Regional WAFv2 WebACL could not directly attach to maintenance-mode App Runner; worker Lambdas used inline stubs and lacked `FROSTLINE_RUNTIME_ROLE=worker` least-privilege separation from `JWT_SECRET_KEY`. | `docker/Dockerfile.api`, `apps/api/Dockerfile.lambda`, `apps/api/src/frostline/core/config.py`, `infra/aws-cdk/lib/compute-events-stack.ts`, `.github/workflows/{ci,deploy-aws}.yml` | **Fixed & Verified.** Hardened `docker/Dockerfile.api` (non-root `frostline`, frozen `uv.lock`, `HEALTHCHECK`); migrated API compute to ECS Fargate + ALB with direct `AWS::WAFv2::WebACLAssociation`; packaged all 3 Lambdas as ECR container images (`Dockerfile.lambda`) with DB-secret-only least privilege; added Trivy secret/misconfig/container scans, `pip-audit`, and `npm audit` gates to CI/CD. |

---

## 2. Core Controls Implemented & Verified Locally

| Security Domain | Control Implemented | Verification Evidence |
|---|---|---|
| **Password Storage** | Argon2id (`time_cost=2`, `memory_cost=65536`, `parallelism=2`) | `test_auth_and_refresh.py` |
| **Session & Token Security** | 15-min HS256 JWT access tokens + 48-byte SHA-256-hashed rotating refresh tokens with family-wide replay revocation | `test_login_refresh_rotation_and_replay_detection` |
| **RBAC & Human Authority** | 4 canonical roles (`citizen`, `field_responder`, `commander`, `admin`); public registration always creates `citizen`; commander/admin approval required for `dispatched` & `closed` actions; SSE stream restricted to responder/commander/admin | `test_rbac_and_idor.py`, `test_outbox_and_sse.py`, `test_phase7_hardening_e2e.py` |
| **IDOR & District Isolation** | User profile guard, conversation owner guard, citizen photo ownership guard, and `assert_district_scope` across all domain endpoints & AI tools | `test_rbac_and_idor.py`, `test_visual_emergency_intelligence.py`, `test_outbox_and_sse.py` |
| **Private Media Evidence** | Pillow format verification, decompression-bomb cap (16 MP), EXIF/IPTC/XMP strip, strict `_validate_storage_key()` traversal check, private S3 `SSE-KMS` required in production, authorized proxy & ≤300 s presigned URLs | `test_visual_emergency_intelligence.py`, `test_stage2_storage_and_scheduler.py` |
| **Stored XSS & SQLi** | `escapeHtml` in Leaflet popups; 100% parameterized SQLAlchemy / bound `text()` queries; API `Content-Security-Policy` | Code audit + `test_stage4_security_observability.py` |
| **Production Fail-Fast Guards** | Production rejects dev JWT/DB secrets, `*` CORS, local disk evidence storage, missing KMS key, and duplicate in-process weather scheduler | `test_phase7_hardening_e2e.py`, `test_stage2_storage_and_scheduler.py` |
| **Tamper-Evident Audit Ledger** | PostgreSQL advisory-locked SHA-256 hash chain verifiable via `/api/v1/audit/verify` | `test_audit_ledger.py` |

---

## 3. Cloud-Dependent Controls & Residual Risks

1. **AWS WAF Edge Rate Limiting (Cloud-Dependent):** In-process `SlidingWindowLimiter` protects single instances and prevents header spoofing, while multi-instance ECS Fargate deployments are protected by `AWS::WAFv2::WebACLAssociation` attached directly to the ALB (verified via CDK assertions/synth; awaits live AWS account deployment).
2. **AWS Secrets Manager & KMS CMK (Cloud-Dependent):** Runtime `FROSTLINE_DB_SECRET_ARN` resolution and `SSE-KMS` encryption are unit-tested locally and wired in CDK, but require live AWS IAM/KMS verification in `ap-south-1`.
3. **Browser Token Storage:** Web sessions currently use `window.sessionStorage` (cleared on tab close). High-assurance government deployments should evaluate migrating refresh tokens to `HttpOnly; Secure; SameSite=Strict` cookies behind a same-site domain (`app.<domain>` / `api.<domain>`).
4. **Frontend Runtime Advisory (Moderate — Accepted Pending Major Upgrade):** `npm audit --omit=dev` in `apps/web` reported **0 high/critical** and **1 moderate** advisory (`i18next <26.3.4`, `GHSA-6jcc-5g8w-32mx` deepExtend prototype/DoS; fix requires breaking major upgrade to `i18next@27.x`). Risk is mitigated because FROSTLINE uses static bundled translation JSON files (never untrusted user input passed to `i18next.addResourceBundle`). Schedule `i18next` v27 migration in a dedicated frontend upgrade PR.
5. **CDK Runtime Audit:** `npm audit --omit=dev` in `infra/aws-cdk` reported **0 vulnerabilities**.
6. **Live AWS Trivy & OIDC Execution:** Trivy filesystem/container/IaC scans and GitHub OIDC deployment gates are configured in `.github/workflows/{ci,deploy-aws}.yml`; live execution occurs in GitHub Actions upon push/dispatch with AWS Environment reviewers configured.
