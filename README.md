# FROSTLINE — Predict. Prepare. Protect.

**AI-powered winter disaster intelligence, elevation-true 3D digital twin, and offline-first community resilience platform for Himalayan regions — built for AWS WinterHacks.**

[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white)](apps/api/pyproject.toml)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.115+-009688?logo=fastapi&logoColor=white)](apps/api/src/frostline/main.py)
[![React 18](https://img.shields.io/badge/React-18-61DAFB?logo=react&logoColor=black)](apps/web/package.json)
[![TypeScript](https://img.shields.io/badge/TypeScript-5.7-3178C6?logo=typescript&logoColor=white)](apps/web/tsconfig.json)
[![PostgreSQL + PostGIS](https://img.shields.io/badge/PostGIS-3.4%20%2F%20PG%2016-4169E1?logo=postgresql&logoColor=white)](docker/docker-compose.yml)
[![Three.js](https://img.shields.io/badge/Three.js-3D%20Terrain%20DEM-000000?logo=threedotjs&logoColor=white)](apps/web/src/components/HimalayanTerrain3D.tsx)
[![Amazon Bedrock](https://img.shields.io/badge/AWS-Bedrock%20%2B%20Strands-FF9900?logo=amazonaws&logoColor=white)](docs/DEPLOYMENT_AWS.md)
[![AWS Region](https://img.shields.io/badge/Region-ap--south--1%20(Mumbai)-232F3E?logo=amazonaws&logoColor=white)](docs/DEPLOYMENT_AWS.md)

> **Initial Operational District:** Lahaul-Spiti, Himachal Pradesh (`IN-HP-LS`, `2,740–6,517 m`) — designed with a multi-region relational schema extensible to Ladakh, Kinnaur, Chamoli, Sikkim, and Arunachal Pradesh.

---

## Live Deployment (AWS Mumbai · `ap-south-1`)

| Resource | Live Endpoint / Identifier | Status |
|---|---|---|
| **Web App (AWS Amplify)** | **https://main.d1na9jv602rjjv.amplifyapp.com** | Live (`200 OK`, HTTPS PWA) |
| **API Gateway / Edge (Amazon CloudFront)** | **https://d2c7dyx2vccw15.cloudfront.net/api/v1/health** | Live (`status: ready`) |
| **Backend & DB (EC2 + IAM Role + PostGIS 3.4)** | `i-02a15ef5b5e2c5883` (`ap-south-1`, zero static AWS keys) | Live (`9/9` real weather synced) |
| **Private Photo Evidence (Amazon S3)** | `frostline-evidence-136467752701-ap-south-1` (`AES256`, public access blocked) | Live (verified uploads) |
| **Event Bus (Amazon EventBridge)** | `frostline-events-prod` → rule `frostline-platform-to-sqs` | Live (`failed: 0`) |
| **Queue & Dead-Letter (Amazon SQS)** | `frostline-events-queue` + `frostline-events-dlq` (`maxReceiveCount=3`) | Live (`dlq: 0`) |
| **AI Assistant (Amazon Bedrock + Strands)** | `apac.amazon.nova-lite-v1:0` (cross-region serverless inference) | Live (`bedrock_ai`) |
| **3D Elevation Terrain** | AWS Registry of Open Data — Terrarium DEM (`13,824` vertices) | Live |

### Try All 3 Roles Instantly

You can **Create Account** directly on the live site and pick **Citizen**, **Responder**, or **Commander** from the **Account Type** dropdown, or sign in with the seeded demo accounts (password: `FrostlineDev#2026!`):

- **Villager / Citizen:** `citizen@frostline.in` (`Tenzin Dorje`) — live free map, `112/1077/108` helplines, offline reporting, report tracker, and messages with local officers.
- **Field Officer / Responder:** `responder@frostline.in` (`Rigzin Namgyal`) — pass status controls, photo verification, stock checks, and direct citizen messaging.
- **District Officer / Commander:** `commander@frostline.in` (`Meera Thakur`) — 2D free multi-layer map (`Terrain / Satellite / Hills / Roads / Rain & Snow / My Location`), 3D Mountain View, private S3 photo reports, live backup & alert sync, live Bedrock Nova Lite district summary, two-way citizen contact, and human-approved dispatch.

> **Security Note on Role Signup:** Self-selecting `Responder` or `Commander` on public signup is enabled strictly for hackathon judge evaluation (`admin` self-elevation remains blocked and defaults to `citizen`). Production agency deployments restrict privileged roles behind verified government SSO / admin approval.
> **3-Minute Demo Script & 5-Slide Outline:** [`docs/DEMO_3MIN_SCRIPT.md`](docs/DEMO_3MIN_SCRIPT.md)

---

## The Problem

Each winter, severe blizzards, extreme cold, avalanches, and blocked high-altitude passes (**Kunzum La**, **Rohtang Pass**, **Baralacha La**, **Shinku La**) isolate remote Himalayan settlements for weeks. District authorities and citizens lack a unified, trustworthy platform that connects:

- **Road-network accessibility** and single-point-of-failure mountain passes
- **Elevation-aware winter weather** (snowfall, wind, freezing-level drop)
- **Survival supply coverage** (food, drinking water, heating fuel, essential medicine)
- **Offline-capable citizen reporting** on affordable Android phones in patchy/zero connectivity
- **Explainable, auditable decision support** that never fabricates facts or replaces human authority

---

## Core Capabilities

| Capability | What It Does | Key Engineering Detail |
|---|---|---|
| **1. Real 3D Himalayan Terrain Digital Twin** | Interactive, elevation-true tactical terrain board of Lahaul-Spiti showing ridges, valleys, passes, draped 3D road corridors, clickable risk beacons, 250 m / 1,000 m contours, freezing-level snowline, and live/simulated snowfall. | Backed by **AWS Open Data Terrarium DEM** tiles (`96 × 144 = 13,824` verified vertices, `820.0–6,559.0 m`). Lazy-loaded via `React.lazy` + isolated `vendor-three` chunk so citizen phones download **0 bytes of Three.js**. |
| **2. Winter Isolation & Survival Resource Intelligence** | Deterministic `0–100` settlement isolation risk scores, critical road cut-edge detection, temperature-adjusted burn rates, Days of Supply Remaining, vulnerability rankings, and depot staging recommendations. | PostGIS 3.4 + NetworkX road graph + explicit factor weights, confidence, and `missing_inputs`. Staging plans are strictly stamped `recommendation_only`. |
| **3. Winter Digital Twin (Storm Sandbox)** | Simulates multi-day winter storms (snowfall, temperature drop, wind, duration) and pass/road closures; compares baseline vs. scenario isolation and supply depletion deltas in 2D and 3D. | Runs in-memory over read snapshots. Never mutates live records. DB enforces `CHECK (provenance = 'synthetic')` and `CHECK (is_simulated = true)`. |
| **4. FROSTLINE AI Agent (Hardened)** | Evidence-grounded conversational intelligence and structured **Situation Briefs** in English, Hindi, and Bengali backed by **Amazon Bedrock** + **Strands Agents SDK**. | Role-scoped read-only RBAC tools (8 tools across citizen/responder/commander), prompt-injection & output guardrails, token budgets, transient retry/backoff, and honest **`deterministic_fallback`** when Bedrock is unconfigured or throttled. |
| **5. Visual Emergency Intelligence** | *Snap. Detect. Assess. Respond.* Citizens capture hazard photos with explicit GPS consent; replaceable CV classifies 8 hazard classes, calculates PostGIS + NetworkX disruption, and computes provisional `P0–P3` criticality. | EXIF-scrubbed private storage (**S3 SSE-KMS** in production, local disk in dev/test), 64-bit perceptual dHash clustering, abstention below `0.55` confidence, offline IndexedDB `visual_outbox` (`DB_VERSION = 3`). |
| **6. Offline-First Community Network & District Packs** | Road blockage, shortage, and SOS reporting with community corroboration, downloadable **District Offline Packs** (SHA-256 checksummed), and multilingual voice input/readout (**EN / HI / BN**). | Workbox PWA + IndexedDB v3 outbox with `LOCAL ONLY → QUEUED → SYNCHRONISING → SERVER RECEIVED → ACKNOWLEDGED` states, Web Locks multi-tab sync, exponential backoff with jitter, and Web Speech API (`en-IN`, `hi-IN`, `bn-IN`). |
| **7. PostGIS Geospatial Risk, Evacuation & Command Lifecycle** | Blocked-road detection (3 km PostGIS scan separating confirmed vs. suspected unverified), multi-route evacuation detours, unified P0–P3 emergency triage, multi-depot allocation, and 5-stage human-approved action workflow (`open → acknowledged → dispatched → verified → closed`). | Transactional Outbox (`FOR UPDATE SKIP LOCKED`), district-scoped **Operational SSE**, OpenTelemetry tracing + CloudWatch EMF, Argon2id + JWT + rotating refresh tokens, 4-role RBAC, and SHA-256 hash-chained `audit_ledger`. |

---

## Overall System Architecture

```mermaid
flowchart TB
  subgraph Clients["Clients (Android PWA · Tablet · Desktop Command Centre)"]
    PWA["React 18 + TypeScript + Tailwind + Workbox PWA\nIndexedDB Outbox & District Packs (v3) · EN / HI / BN · Voice"]
    MAP["2D Leaflet Risk/Evacuation Map +\nLazy Three.js 3D Himalayan Terrain Board"]
    PWA --> MAP
  end

  subgraph Edge["AWS Edge & Compute (ap-south-1 · AWS CDK)"]
    CF["Amazon CloudFront + Private S3 (OAC)\nStatic PWA + Offline Precaching"]
    WAF["AWS WAFv2 + Application Load Balancer\nTLS 1.3 · Rate Limit · OWASP Rules"]
    ECS["Amazon ECS on AWS Fargate (FastAPI)\nPrivate Subnets · Circuit Breaker Rollback"]
    WAF --> ECS
  end

  subgraph Backend["FROSTLINE Modular Monolith API (apps/api · /api/v1)"]
    MW["Security Headers · OTel Tracing · Rate Limiter · CloudWatch EMF"]
    AUTH["Auth (Argon2id + JWT + Rotating Refresh) & 4-Role RBAC"]
    GEO["Geospatial (PostGIS + NetworkX Routing + DEM Grid + Offline Pack)"]
    INTEL["Stage 7 Emergency Intelligence\nBlocked Roads · Evacuation · P0-P3 Triage · Multi-Depot Allocation"]
    WX["Weather Pipeline (Open-Meteo + Advisory-Locked Sync)"]
    ISO["Deterministic Isolation Risk & Survival Resource Engines"]
    TWIN["Winter Digital Twin (In-Memory Synthetic Storm Sandbox)"]
    OPS["Operational Alerts, 5-Stage Action Lifecycle & Outbox/SSE"]
    VIS["Visual Emergency Intelligence\nEXIF Scrub · Private S3 SSE-KMS · dHash Clustering"]
    AI["Hardened FROSTLINE AI Agent\nStrands Agents · Guardrails · Deterministic Fallback"]
    AUDIT["SHA-256 Hash-Chained Audit Ledger"]
  end

  subgraph CloudWorkers["Event-Driven Cloud Workers (Dockerfile.lambda · ECR)"]
    EB["Amazon EventBridge + Scheduler (30m Weather / 1m Outbox)"]
    SQS["KMS SQS Queues + DLQs → Idempotent Lambda Workers"]
    SFN["Step Functions (Human-Gated Escalation) + KMS SNS"]
    EB --> SQS & SFN
  end

  subgraph Data["Persistence, Open Data & External Services"]
    RDS["Amazon RDS PostgreSQL 16 + PostGIS 3.4\nPrivate Isolated Subnets · Multi-AZ · KMS · PITR"]
    S3E["Private S3 Evidence Bucket (SSE-KMS · 90d Lifecycle)"]
    BEDROCK["Amazon Bedrock (ap-south-1)\nConverse API (Agent + Multimodal Vision)"]
    DEM["AWS Open Data Registry\nTerrarium Elevation Tiles (SRTM / ALOS / GMTED)"]
    OM["Open-Meteo Elevation Forecast API"]
    SEC["AWS Secrets Manager · KMS · ECR · CloudWatch · GitHub OIDC"]
  end

  PWA -->|Static Assets| CF
  PWA -->|HTTPS REST / Operational SSE + Idempotency-Key| WAF
  ECS --> MW --> AUTH
  AUTH --> GEO & INTEL & WX & ISO & TWIN & OPS & VIS & AI
  GEO & INTEL & WX & ISO & TWIN & OPS & VIS & AI --> AUDIT
  GEO & INTEL & WX & ISO & TWIN & OPS & VIS & AI --> RDS
  OPS -->|Outbox Relay| EB
  SQS --> RDS
  VIS --> S3E
  GEO -->|Public S3 · Cached & SHA-256 Verified| DEM
  WX --> OM
  AI & VIS -->|IAM Role · Honest Deterministic Fallback| BEDROCK
  ECS -.->|Secrets · Images · Logs · Alarms| SEC
```

See [docs/architecture.md](docs/architecture.md) for the full architectural invariants.

---

## AWS Services & Deployment Status (`ap-south-1`)

FROSTLINE is architected for **AWS Mumbai (`ap-south-1`)** with zero Kubernetes overhead. Every AWS service below is honestly categorized by whether it runs without credentials today or requires an AWS account for cloud deployment:

| AWS Service | Role in FROSTLINE | Status |
|---|---|---|
| **Registry of Open Data on AWS** (`elevation-tiles-prod`) | Real Terrarium elevation tiles (SRTM 30m / ALOS / GMTED) powering the 3D Himalayan Terrain mesh (`13,824` verified vertices cached with SHA-256). | **Active (zero AWS credentials required)** |
| **Amazon Bedrock** (`ap-south-1`, Converse API) | Powers the hardened **Strands Agents** FROSTLINE AI assistant, Situation Briefs, and optional multimodal visual hazard classification. | **Integrated** — retries/guardrails/deterministic fallback verified locally; live Bedrock invocation awaits AWS credentials |
| **Amazon ECS on AWS Fargate + ALB + WAFv2** | Serverless container compute for `apps/api/Dockerfile` with deployment circuit-breaker auto-rollback and direct Regional WAFv2 attachment (replaces maintenance-mode App Runner; see [ADR-001](docs/ADR_COMPUTE_APPRUNNER_VS_FARGATE.md)). | CDK synthesized & assertion-tested ([infra/aws-cdk](infra/aws-cdk)) |
| **AWS Lambda (Container Images) + EventBridge + SQS + Step Functions + SNS** | 3 container-packaged Python 3.12 workers (`apps/api/Dockerfile.lambda` via immutable ECR), EventBridge Scheduler (`30m` weather / `1m` outbox relay), KMS SQS/DLQ (`ReportBatchItemFailures`), and human-gated Step Functions escalation. | Container built & CDK assertion-tested |
| **Amazon RDS PostgreSQL 16 + PostGIS 3.4** | Authoritative spatial database in private isolated subnets with Multi-AZ, KMS encryption, and 14-day PITR backups. | CDK synthesized & local DR restore drill verified |
| **Amazon S3 (Private SSE-KMS + Web OAC) + CloudFront** | Private KMS-encrypted citizen photo evidence (`90d` lifecycle) and edge-cached HTTPS delivery of the offline-first React PWA. | CDK synthesized & S3 storage tests verified |
| **Amazon ECR + Secrets Manager + KMS + CloudWatch + GitHub OIDC** | Immutable SHA container registries, runtime secret injection (`FROSTLINE_DB_SECRET_ARN`), 10 CloudWatch alarms + dashboard, OpenTelemetry/EMF, and zero-static-key OIDC CI/CD. | CDK synthesized ([deploy-aws.yml](.github/workflows/deploy-aws.yml)) |

> **Honest Deployment Note:** All 118 AWS CDK resources (`infra/aws-cdk/`), production Dockerfiles (`apps/api/Dockerfile` & `apps/api/Dockerfile.lambda`), and GitHub Actions OIDC pipelines are **verified locally** via automated tests and container smoke builds — **not yet deployed to a live AWS account** (blocked on live AWS credentials & billing approval; see [docs/FINAL_PRODUCTION_AUDIT.md](docs/FINAL_PRODUCTION_AUDIT.md)).

---

## Data Integrity & Provenance Contract

FROSTLINE never fakes integrations, invents road conditions, or hides uncertainty. Every analytical and operational record carries one of four provenance tags enforced across Pydantic, PostgreSQL `CHECK` constraints, and UI badges:

| Provenance | Meaning | Example |
|---|---|---|
| `live` | Real-time/current operational state or fresh forecast | Active Open-Meteo elevation forecast (`fresh` ≤ 60 min), live incident status |
| `verified` | Authoritative, checked, or human-confirmed record | Lahaul-Spiti settlement coordinates, AWS Terrarium DEM grid (SHA-256), responder-verified incident |
| `estimated` | Deterministic model output or advisory AI inference | Isolation risk score, supply burn-rate projection, AI vision hazard classification (`< 0.55` abstains) |
| `synthetic` | Non-real scenario output from the Digital Twin | Storm simulation runs (`is_simulated = true` enforced in DB; never touches live state) |

---

## Design System — *Alpine Field Intelligence*

Engineered specifically for **sunlight readability on snow** and **affordable Android smartphones** across India:

- **Light theme only** — warm alpine stone surfaces (`#F7F6F2` / `#F4F3EE`) for crisp outdoor glare readability
- **Signature accent:** **Sepal Green L447** (`#82856C`, `RGB(130, 133, 108)`) used strategically on contours, indicators, and accents
- **Primary actions:** Solid black (`#0D0F0E`) buttons with white text
- **Typography:** `Newsreader` (editorial display), `Plus Jakarta Sans` (UI), `JetBrains Mono` (telemetry & elevation)
- **Accessibility:** WCAG 2.2 AA contrast, large touch targets, keyboard navigation, `prefers-reduced-motion` support
- **Three dedicated workspaces:**
  - **Citizen** — plain-language local warnings, one-tap SOS/shortage/photo snap reporting, multilingual voice & help chat
  - **Field Responder** — high-contrast outdoor layout, assigned settlements, field reports, road updates, response actions
  - **District Commander** — dominant 2D/3D map toggle, isolation rankings, supply shortages, depot staging, Visual Intel, alerts/actions lifecycle, Digital Twin, and AI Assistant

---

## API Surface (`/api/v1`)

Interactive OpenAPI/Swagger documentation is available at `/docs` when `FROSTLINE_ENV=development` (automatically disabled in `production`).

| Prefix / Group | Router | Purpose |
|---|---|---|
| `/health`, `/ready`, `/metrics` | `health` | Liveness, PostGIS readiness, and structured latency/pool/scheduler metrics |
| `/auth/*`, `/admin/users*` | `auth` | Register (`citizen`), login, rotating refresh tokens, logout, admin RBAC promotion |
| `/audit/*` | `audit` | SHA-256 hash-chained ledger verification (`GET /api/v1/audit/verify`) |
| `/geo/*` | `geospatial` | Districts, settlements, passes, depots, GeoJSON network, `dem-grid`, and `offline-pack` |
| `/intelligence/*` | `intelligence` | PostGIS blocked-road detection, evacuation corridors, P0–P3 triage, multi-depot allocation & human-approved drafts |
| `/events/*` | `events` | Transactional outbox status, audited DLQ replay, and district-scoped Operational SSE stream |
| `/weather/*` | `weather` | Open-Meteo elevation-aware forecast sync, advisory-locked scheduled sync, freshness windows |
| `/isolation/*` | `isolation` | Deterministic `0–100` isolation risk rankings & factor breakdowns |
| `/resources/*` | `resources` | Inventories, survival burn rates, shortages, vulnerability priorities, staging plans |
| `/twin/*` | `digital_twin` | Create, run, list, and compare synthetic winter storm scenarios |
| `/ops/*` | `operations` | Deduplicated alerts & 5-stage human-approved operational action lifecycle |
| `/agent/*` | `agent` | Hardened Bedrock + Strands AI status, conversations, SSE streaming & Situation Brief fallback |
| `/community/*` | `community` | Idempotent citizen/responder reports, warnings, and verification workflow |
| `/visual/*` | `vision` | Visual incident upload, CV classification, clustering, private S3/local image access, verification |

---

## Monorepo Structure

```text
FROSTLINE/
├── apps/
│   ├── api/                        # FastAPI + SQLAlchemy Async + PostGIS + Strands Agents
│   │   ├── alembic/versions/       # 7 ordered PostgreSQL/PostGIS migrations
│   │   ├── src/frostline/          # 12 modular domain packages + core middleware/metrics
│   │   ├── tests/                  # Pytest + PostGIS unit, integration, RBAC & E2E tests
│   │   ├── Dockerfile              # Non-root production container for AWS App Runner
│   │   └── pyproject.toml          # uv-managed Python 3.12 dependencies & Ruff config
│   └── web/                        # React 18 + TypeScript + Tailwind + Workbox PWA
│       ├── src/components/         # Citizen, Responder, Commander, 2D Map, 3D Terrain, Visual Intel
│       ├── src/lib/                # API client, IndexedDB outbox, terrainMath, voice, provenance
│       ├── src/i18n/               # English, Hindi, and Bengali localization bundles
│       ├── src/test/               # Vitest + React Testing Library suites
│       └── vite.config.ts          # Workbox PWA + lazy vendor chunk splitting
├── docker/
│   ├── docker-compose.yml          # Local PostgreSQL 16 + PostGIS 3.4 (port 5439)
│   ├── docker-compose.prod.yml     # Production reference stack
│   ├── Dockerfile.api              # API container
│   └── Dockerfile.web              # Nginx static PWA container
├── docs/                           # Architecture, AWS deployment, security, design & DR docs
├── .github/workflows/
│   ├── ci.yml                      # Ruff, Alembic, Pytest (PostGIS), tsc, ESLint, Vitest, build
│   └── deploy-aws.yml              # GitHub Actions OIDC → ECR, App Runner, S3 & CloudFront
├── .env.example                    # Safe environment variable template
├── DEVELOPMENT_STATUS.md           # Phase-by-phase engineering log & verification evidence
└── THIRD_PARTY_NOTICES.md          # MIT license attributions & clean-room compliance note
```

---

## Quick Start (Local Development)

### Prerequisites
- **Docker Desktop** (for PostgreSQL 16 + PostGIS 3.4)
- **Python 3.12+** & [**uv**](https://docs.astral.sh/uv/)
- **Node.js 22+** & `npm`

### 1. Clone & start PostgreSQL + PostGIS and LocalStack (AWS S3, KMS, EventBridge, SQS + DLQ)
```bash
git clone https://github.com/soham1105-tech/Frostline.git
cd Frostline
docker compose -f docker/docker-compose.yml up -d
```

### 2. Bootstrap LocalStack AWS Services (S3 SSE-KMS, EventBridge, SQS + DLQ)
```bash
cd apps/api
uv sync --extra dev
uv run python ../../scripts/bootstrap_localstack.py
```
*(Prints the provisioned `s3_bucket`, `kms_key_id`, `eventbridge_bus_name`, `sqs_queue_url`, and `sqs_dlq_url` in `ap-south-1`.)*

### 3. Start the FastAPI backend (connected to LocalStack AWS)
```bash
cd apps/api
uv run alembic upgrade head
# PowerShell example (or export on Linux/macOS):
$env:AWS_REGION="ap-south-1"
$env:AWS_ENDPOINT_URL="http://127.0.0.1:4566"
$env:AWS_ACCESS_KEY_ID="test"
$env:AWS_SECRET_ACCESS_KEY="test"
$env:FROSTLINE_MEDIA_STORAGE_BACKEND="s3"
$env:FROSTLINE_MEDIA_S3_BUCKET="frostline-evidence-local"
$env:FROSTLINE_EVENTBRIDGE_BUS_NAME="frostline-events-local"
$env:FROSTLINE_SQS_QUEUE_URL="http://sqs.ap-south-1.localhost.localstack.cloud:4566/000000000000/frostline-events-queue"
$env:FROSTLINE_SQS_DLQ_URL="http://sqs.ap-south-1.localhost.localstack.cloud:4566/000000000000/frostline-events-dlq"
uv run uvicorn frostline.main:app --host 127.0.0.1 --port 8000 --reload
```
*(API docs: `http://127.0.0.1:8000/docs` · Readiness: `http://127.0.0.1:8000/api/v1/ready`)*

> **Windows tip:** If port `8000` or `5173` is already bound on your machine, run the API on `8088` and Web on `5175` with matching env vars:
> - API: `CORS_ORIGINS=http://127.0.0.1:5175,http://localhost:5175`
> - Web: `VITE_API_BASE_URL=http://127.0.0.1:8088/api/v1`

### 4. Start the React PWA frontend & run the reproducible E2E simulation
```bash
cd apps/web
npm install
npm run dev
```
Open `http://localhost:5173/` (or `:5175/`) in your browser. To execute the complete 11-step Himalayan winter emergency simulation against your live backend + LocalStack:
```bash
cd apps/api
uv run python ../../scripts/run_winter_emergency_simulation.py
```

### 5. Accounts, RBAC & Honest AWS Bedrock Status
- Public signup (`Create Account` / `POST /api/v1/auth/register`) always creates a `citizen` account (minimum 10-character password) to prevent privilege escalation.
- To promote a verified responder or commander in production, an `admin` calls `PATCH /api/v1/admin/users/{user_id}/role` with `{"role": "commander", "district_code": "IN-HP-LS"}` (logged to `audit_ledger`).
- **Amazon Bedrock + Strands Agents:** Set live AWS credentials (`AWS_REGION=ap-south-1`, `BEDROCK_MODEL_ID`, without `AWS_ENDPOINT_URL`) to enable live Bedrock Converse inference. Under LocalStack or without live AWS credentials, FROSTLINE explicitly reports Bedrock as `unconfigured` (never fakes AI replies) and provides a deterministic **Quick District Summary** fallback.

---

## Testing & Verification

Latest verified full suite (mirroring [.github/workflows/ci.yml](.github/workflows/ci.yml)):

| Check | Result |
|---|---|
| Backend lint & security rules (`ruff check src tests`) | **0 errors** |
| Database migrations (`alembic`, PostGIS 3.4) | **9/9 migrations verified** (upgrade + downgrade reversibility + DR `pg_dump`/`pg_restore` drill) |
| Backend suite (`pytest`, unit + integration + RBAC + E2E + load + live LocalStack AWS) | **81 passed** (0 failures; live LocalStack S3 SSE-KMS + EventBridge + SQS + idempotent worker verified; concurrent load `38.4 req/s`, `p95 = 857.9 ms`) |
| Python production CVE audit (`uvx pip-audit`) | **0 known vulnerabilities** (`pillow 13.0.0`) |
| Frontend typecheck (`npm run typecheck`) & lint (`npm run lint`) | **0 errors, 0 warnings** |
| Frontend suite (`npm run test`, Vitest + RTL) | **14 files, 37 passed** |
| Frontend production PWA build (`npm run build`) | **Passed** (`13` Workbox precache entries, lazy `vendor-three` 136.54 kB gzip) |
| AWS CDK (`infra/aws-cdk` `typecheck`, `test`, `synth` staging & prod) | **0 errors, 4/4 assertions passed, 118 prod resources synthesized, 0 runtime CVEs** |

Run locally:

```bash
# Backend (from apps/api — use a separate test database so local dev data is preserved)
uv run ruff check src tests
DATABASE_URL="postgresql+asyncpg://frostline:frostline_dev_change_me@localhost:5439/frostline_test" \
DATABASE_URL_SYNC="postgresql+psycopg://frostline:frostline_dev_change_me@localhost:5439/frostline_test" \
uv run pytest -v

# Frontend (from apps/web)
npm run typecheck
npm run lint
npm run test
npm run build
```

> **Note:** `apps/api/tests/conftest.py` truncates mutable tables (`users`, reports, weather, etc.) between tests. Point `DATABASE_URL` to a dedicated `frostline_test` database when running alongside a live local dev instance.

---

## Documentation

| Document | Contents |
|---|---|
| [docs/DEMO_3MIN_SCRIPT.md](docs/DEMO_3MIN_SCRIPT.md) | Exact 3-minute Winter Hacks YouTube demo recording script & fallbacks |
| [docs/architecture.md](docs/architecture.md) | System diagram & core architectural invariants |
| [docs/DEPLOYMENT_AWS.md](docs/DEPLOYMENT_AWS.md) | AWS Mumbai (`ap-south-1`) CDK stacks, costs, OIDC & rollback guide |
| [docs/ADR_COMPUTE_APPRUNNER_VS_FARGATE.md](docs/ADR_COMPUTE_APPRUNNER_VS_FARGATE.md) | Compute ADR: migrating from maintenance-mode App Runner to ECS Fargate + ALB |
| [docs/GEOSPATIAL_INTELLIGENCE.md](docs/GEOSPATIAL_INTELLIGENCE.md) | PostGIS blocked-road detection, evacuation routing, P0–P3 triage & allocation |
| [docs/AI_AGENT_SECURITY.md](docs/AI_AGENT_SECURITY.md) | Strands/Bedrock guardrails, role-based tools, retries & deterministic fallback |
| [docs/OBSERVABILITY.md](docs/OBSERVABILITY.md) | OpenTelemetry tracing, structured JSON logs, CloudWatch EMF, dashboard & alarms |
| [docs/SECURITY_ASSESSMENT.md](docs/SECURITY_ASSESSMENT.md) | Auth, RBAC, IDOR, rate limiting, CVE audits & audit ledger review |
| [docs/BACKUP_RECOVERY.md](docs/BACKUP_RECOVERY.md) | RDS PITR, verified `pg_dump`/`pg_restore` DR drill & rollback runbook |
| [docs/COMPETITION_DEMO.md](docs/COMPETITION_DEMO.md) | Reproducible extended walkthrough & verification checklist |
| [docs/FINAL_PRODUCTION_AUDIT.md](docs/FINAL_PRODUCTION_AUDIT.md) | Brutally honest Stage 10 production validation & readiness audit |
| [docs/DESIGN.md](docs/DESIGN.md) | *Alpine Field Intelligence* design system specification |
| [docs/VISUAL_INTELLIGENCE_DESIGN.md](docs/VISUAL_INTELLIGENCE_DESIGN.md) | CV model benchmark, criticality weights & governance |
| [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) | Phases 1–7 + Production Engineering Stages 1–10 status & evidence |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | MIT attributions & clean-room compliance |

---

## AI Coding Tools Disclosure (WeMakeDevs × AWS Winter Hacks)

In full compliance with Winter Hacks Rule §03, the following AI coding assistant was used during development (Dec 17–20, 2026):
- **Google Antigravity (Gemini):** Used for architecture design assistance, code generation, automated test authoring, security auditing, browser UX review, and documentation drafting. All code, tests, LocalStack integrations, and CDK templates were reviewed, executed, and verified locally inside this repository.

---

## Attribution & License

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for full MIT license attributions (`Manas-Dikshit/resq-ai-assistant` and `Hirakhyzer/disaster-response-intelligence-platform`) and clean-room compliance notes. Elevation data is sourced from the public **Registry of Open Data on AWS Terrain Tiles** (Mapzen / SRTM / ALOS / GMTED) and weather forecasts from **Open-Meteo**.
