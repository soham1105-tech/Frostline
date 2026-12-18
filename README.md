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
| **4. FROSTLINE AI Agent** | Evidence-grounded conversational intelligence in English, Hindi, and Bengali backed by **Amazon Bedrock** + **Strands Agents SDK**. | 5 typed, **read-only**, district-scoped RBAC tools (`get_village_status`, `get_weather_risk`, `get_resource_status`, `rank_villages`, `simulate_storm`). Gracefully exposes `unconfigured` / `unavailable` without AWS credentials — never fakes replies. |
| **5. Visual Emergency Intelligence** | *Snap. Detect. Assess. Respond.* Citizens capture hazard photos with explicit GPS consent; replaceable CV classifies 8 hazard classes, calculates PostGIS + NetworkX disruption, and computes provisional `P0–P3` criticality. | EXIF-scrubbed private storage, 64-bit perceptual dHash + spatial-temporal clustering (suppresses duplicate corroboration), abstention below `0.55` confidence, offline IndexedDB `visual_outbox` (`DB_VERSION = 2`). |
| **6. Offline-First Community Network & PWA** | Road blockage, shortage, and SOS reporting with community corroboration, location-specific warnings, and multilingual voice input/readout (**EN / HI / BN**). | Workbox PWA + IndexedDB outbox with UUIDv4 `Idempotency-Key`, exponential backoff, conflict detection, and restart recovery. Web Speech API (`en-IN`, `hi-IN`, `bn-IN`). |
| **7. Operational Command Lifecycle & Auditability** | Deduplicated alerts and 5-stage action workflow (`open → acknowledged → dispatched → verified → closed`) with role-gated approvals and optimistic locking. | Argon2id + JWT + rotating refresh tokens, 4-role RBAC (`citizen`, `field_responder`, `commander`, `admin`), district isolation, and SHA-256 hash-chained `audit_ledger` under `pg_advisory_xact_lock`. |

---

## Overall System Architecture

```mermaid
flowchart TB
  subgraph Clients["Clients (Android PWA · Tablet · Desktop Command Centre)"]
    PWA["React 18 + TypeScript + Tailwind + Workbox PWA\nIndexedDB Outbox & Cache (v2) · EN / HI / BN · Web Speech API"]
    MAP["2D Leaflet Topo/OSM Map +\nLazy Three.js 3D Himalayan Terrain Board"]
    PWA --> MAP
  end

  subgraph Edge["AWS Edge & Compute (ap-south-1 / CloudFront)"]
    CF["Amazon CloudFront + Private S3 (OAC)\nStatic PWA + Offline Precaching"]
    AR["AWS App Runner (FastAPI + Uvicorn · HTTPS)\nVPC Connector · IAM Instance Role"]
  end

  subgraph Backend["FROSTLINE Modular Monolith API (apps/api · /api/v1)"]
    MW["Security Headers · X-Request-ID · Rate Limiter · Metrics"]
    AUTH["Auth (Argon2id + JWT + Rotating Refresh) & 4-Role RBAC"]
    GEO["Geospatial (PostGIS + NetworkX Road Graph + DEM Grid)"]
    WX["Weather Pipeline (Open-Meteo Elevation Forecasts + Scheduler)"]
    ISO["Deterministic Isolation Risk & Survival Resource Engines"]
    TWIN["Winter Digital Twin (In-Memory Synthetic Storm Sandbox)"]
    OPS["Operational Alerts & 5-Stage Human-Approved Action Lifecycle"]
    COMM["Community Network (Idempotent Reports + Verification)"]
    VIS["Visual Emergency Intelligence\nEXIF Scrub · dHash Clustering · Provisional P0–P3 Criticality"]
    AI["FROSTLINE AI Agent\nStrands Agents + 5 Read-Only RBAC Tools"]
    AUDIT["SHA-256 Hash-Chained Audit Ledger"]
  end

  subgraph Data["Persistence, Open Data & External Services"]
    RDS["Amazon RDS PostgreSQL 16 + PostGIS 3.4\nPrivate Subnet · KMS · PITR"]
    BEDROCK["Amazon Bedrock (ap-south-1)\nConverse API (Agent + Multimodal Vision)"]
    DEM["AWS Open Data Registry\nTerrarium Elevation Tiles (SRTM / ALOS / GMTED)"]
    OM["Open-Meteo Elevation Forecast API"]
    SEC["AWS Secrets Manager · Amazon ECR · CloudWatch · Route 53 + ACM"]
  end

  PWA -->|Static Assets| CF
  PWA -->|HTTPS REST / SSE + Idempotency-Key| AR
  AR --> MW --> AUTH
  AUTH --> GEO & WX & ISO & TWIN & OPS & COMM & VIS & AI
  GEO & WX & ISO & TWIN & OPS & COMM & VIS & AI --> AUDIT
  GEO & WX & ISO & TWIN & OPS & COMM & VIS & AI --> RDS
  GEO -->|Public S3 · Cached & SHA-256 Verified| DEM
  WX --> OM
  AI & VIS -->|IAM Role · Honest Fallback if Unconfigured| BEDROCK
  AR -.->|Secrets · Images · Logs| SEC
```

See [docs/architecture.md](docs/architecture.md) for the full architectural invariants.

---

## AWS Services & Deployment Status (`ap-south-1`)

FROSTLINE is architected for **AWS Mumbai (`ap-south-1`)** with zero Kubernetes overhead. Every AWS service below is honestly categorized by whether it runs without credentials today or requires an AWS account for cloud deployment:

| AWS Service | Role in FROSTLINE | Status |
|---|---|---|
| **Registry of Open Data on AWS** (`elevation-tiles-prod`) | Real Terrarium elevation tiles (SRTM 30m / ALOS / GMTED) powering the 3D Himalayan Terrain mesh (`13,824` verified vertices cached with SHA-256). | **Active (zero AWS credentials required)** |
| **Amazon Bedrock** (`ap-south-1`, Converse API) | Powers the **Strands Agents** FROSTLINE AI assistant and optional multimodal visual hazard classification (`BedrockVisionProvider`). | **Integrated** — uses standard AWS credential chain / IAM role; reports `unconfigured` when absent |
| **AWS App Runner** + VPC Connector | Managed HTTPS compute for `apps/api/Dockerfile` (non-root container, autoscaling, `/api/v1/ready` health check). | Deployment-ready ([deploy-aws.yml](.github/workflows/deploy-aws.yml)) |
| **Amazon RDS PostgreSQL 16 + PostGIS 3.4** | Managed spatial database in private subnets with KMS encryption and automated PITR backups. | Deployment-ready ([DEPLOYMENT_AWS.md](docs/DEPLOYMENT_AWS.md)) |
| **Amazon S3 (private) + CloudFront (OAC)** | Edge-cached HTTPS delivery of the offline-first React PWA across India. | Deployment-ready ([deploy-aws.yml](.github/workflows/deploy-aws.yml)) |
| **Amazon ECR** | Private container registry for `frostline-api` images built via GitHub Actions OIDC. | Deployment-ready |
| **AWS Secrets Manager** | Runtime injection of `JWT_SECRET_KEY`, `DATABASE_URL`, and `DATABASE_URL_SYNC` (no static secrets in env files). | Deployment-ready |
| **Amazon CloudWatch** | Structured JSON logs (`frostline.http`, scheduler, errors) and alarms. | Deployment-ready |
| **Amazon Route 53 + ACM** | Custom domains (`app.<domain>`, `api.<domain>`) and managed TLS certificates. | Deployment-ready |

> **Honest Deployment Note:** All Dockerfiles, production Compose, and GitHub Actions OIDC AWS deployment workflows are included and tested locally, **not yet deployed to a live paid AWS account**. Provisioning instructions are documented in [docs/DEPLOYMENT_AWS.md](docs/DEPLOYMENT_AWS.md).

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
| `/geo/*` | `geospatial` | Districts, settlements, passes, depots, GeoJSON road network, and `dem-grid` |
| `/weather/*` | `weather` | Open-Meteo elevation-aware forecast sync, latest snapshots, freshness windows |
| `/isolation/*` | `isolation` | Deterministic `0–100` isolation risk rankings & factor breakdowns |
| `/resources/*` | `resources` | Inventories, survival burn rates, shortages, vulnerability priorities, staging plans |
| `/twin/*` | `digital_twin` | Create, run, list, and compare synthetic winter storm scenarios |
| `/ops/*` | `operations` | Deduplicated alerts & 5-stage human-approved operational action lifecycle |
| `/agent/*` | `agent` | Bedrock + Strands AI status, conversations, and SSE-streaming grounded responses |
| `/community/*` | `community` | Idempotent citizen/responder reports, warnings, and verification workflow |
| `/visual/*` | `vision` | Visual incident upload, CV classification, clustering, image access, verification |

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

### 1. Clone & start PostgreSQL + PostGIS
```bash
git clone https://github.com/soham1105-tech/Frostline.git
cd Frostline
docker compose -f docker/docker-compose.yml up -d --wait
```

### 2. Start the FastAPI backend
```bash
cd apps/api
uv sync --extra dev
uv run alembic upgrade head
uv run uvicorn frostline.main:app --host 127.0.0.1 --port 8000 --reload
```
*(API docs: `http://127.0.0.1:8000/docs` · Health: `http://127.0.0.1:8000/api/v1/health`)*

> **Windows tip:** If port `8000` or `5173` is already bound on your machine, run the API on `18000` and Web on `5179` with matching env vars:
> - API: `CORS_ORIGINS=http://127.0.0.1:5179,http://localhost:5179`
> - Web: `VITE_API_BASE_URL=http://127.0.0.1:18000/api/v1`

### 3. Start the React PWA frontend
```bash
cd apps/web
npm install
npm run dev
```
Open `http://127.0.0.1:5173/` in your browser.

### 4. Accounts & Roles (RBAC)
- Public signup (`Create Account` / `POST /api/v1/auth/register`) always creates a `citizen` account (minimum 10-character password) to prevent privilege escalation.
- To promote a verified responder or commander in production, an `admin` calls `PATCH /api/v1/admin/users/{user_id}/role` with `{"role": "commander", "district_code": "IN-HP-LS"}` (logged to `audit_ledger`).
- Optional **Amazon Bedrock** AI: set `AWS_REGION=ap-south-1`, `BEDROCK_MODEL_ID`, and standard AWS credentials (`aws configure` or IAM role). Without credentials, the app remains fully functional and honestly displays `unconfigured` in the AI Assistant and Visual Intel panels.

---

## Testing & Verification

Latest verified full suite (mirroring [.github/workflows/ci.yml](.github/workflows/ci.yml)):

| Check | Result |
|---|---|
| Backend lint (`ruff check src tests`) | **0 errors** |
| Database migrations (`alembic upgrade head`, clean PostGIS 3.4) | **7/7 migrations applied cleanly** |
| Backend suite (`pytest`, unit + integration + RBAC + E2E) | **53 passed** |
| Frontend typecheck (`npm run typecheck`) | **0 errors** |
| Frontend lint (`npm run lint`) | **0 errors** |
| Frontend suite (`npm run test`, Vitest + RTL) | **9 files, 23 passed** |
| Frontend production PWA build (`npm run build`) | **Passed** (`HimalayanTerrain3D` 11.57 kB gzip; lazy `vendor-three` 136.54 kB gzip) |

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
| [docs/architecture.md](docs/architecture.md) | System diagram & 8 core architectural invariants |
| [docs/DEPLOYMENT_AWS.md](docs/DEPLOYMENT_AWS.md) | Step-by-step AWS Mumbai (`ap-south-1`) deployment guide |
| [docs/ENVIRONMENT.md](docs/ENVIRONMENT.md) | Environment variables & production guardrails |
| [docs/SECURITY_ASSESSMENT.md](docs/SECURITY_ASSESSMENT.md) | Auth, RBAC, IDOR, rate limiting, audit ledger & XSS/CSRF review |
| [docs/BACKUP_RECOVERY.md](docs/BACKUP_RECOVERY.md) | RDS backup, PITR & disaster recovery runbook |
| [docs/DESIGN.md](docs/DESIGN.md) | *Alpine Field Intelligence* design system specification |
| [docs/VISUAL_INTELLIGENCE_DESIGN.md](docs/VISUAL_INTELLIGENCE_DESIGN.md) | CV model benchmark, criticality weights & governance |
| [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md) | Phase 1–7 + Visual Intel + 3D Terrain status & evidence |
| [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) | MIT attributions & clean-room compliance |

---

## Attribution & License

See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for full MIT license attributions (`Manas-Dikshit/resq-ai-assistant` and `Hirakhyzer/disaster-response-intelligence-platform`) and clean-room compliance notes. Elevation data is sourced from the public **Registry of Open Data on AWS Terrain Tiles** (Mapzen / SRTM / ALOS / GMTED) and weather forecasts from **Open-Meteo**.
