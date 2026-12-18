# FROSTLINE — System Architecture

**Product:** FROSTLINE — Predict. Prepare. Protect.  
**Initial Operational District:** Lahaul-Spiti, Himachal Pradesh (`IN-HP-LS`, `2,740–6,517 m`)  
**Extensibility:** Multi-region/multi-district Himalayan schema (`regions` → `districts` → `settlements`, `mountain_passes`, `road_segments`, `supply_depots`).

---

## 1. High-Level System Architecture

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
    MW["Security Headers · X-Request-ID · Sliding-Window Rate Limiter · Metrics"]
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
    SEC["AWS Secrets Manager + CloudWatch + ECR"]
  end

  PWA -->|Static Assets| CF
  PWA -->|HTTPS REST / SSE + Idempotency-Key| AR
  AR --> MW --> AUTH
  AUTH --> GEO & WX & ISO & TWIN & OPS & COMM & VIS & AI
  GEO & WX & ISO & TWIN & OPS & COMM & VIS & AI --> AUDIT
  GEO & WX & ISO & TWIN & OPS & COMM & VIS & AI --> RDS
  GEO -->|Public S3 · Cached & SHA-256 Verified| DEM
  WX --> OM
  AI & VIS -->|IAM Role · Graceful Fallback if Unconfigured| BEDROCK
  AR -.->|Secrets · Logs · Images| SEC
```

---

## 2. Core Architectural Invariants

1. **Four-Class Data Provenance Contract:** Every operational and analytical record is explicitly classified as `live`, `verified`, `estimated`, or `synthetic` — enforced by Pydantic schemas, PostgreSQL `CHECK` constraints, API responses, and light-theme WCAG 2.2 AA UI badges.
2. **Zero Fabricated Data:** Mountain passes and road segments default to `operational_status = 'unknown'`. Settlement demographics and inventories are never pre-populated with guesses; engines surface `insufficient_data`, `missing_inputs`, and reduced confidence transparently. Elevation meshes come strictly from verified AWS Open Data Terrarium tiles (`503 dem_unavailable` if uncached and offline — never procedural noise).
3. **Strict Forecast vs. Observation Separation:** Open-Meteo data is stored strictly as `observation_type = 'model_forecast'` with explicit freshness windows (`fresh` ≤ 60m, `stale` ≤ 360m, `expired` > 360m, `unavailable`).
4. **Deterministic Core + Read-Only AI:** Isolation scores (`0–100`), temperature-adjusted survival supply burn rates, depot staging recommendations, Digital Twin storm shockwaves, and visual incident criticality scores (`P0–P3` provisional) are 100% deterministic Python calculations. The Strands/Bedrock AI agent can only invoke 5 typed, read-only, RBAC-scoped tools and can never execute emergency actions or mutate records.
5. **Advisory Computer Vision with Abstention:** Visual Emergency Intelligence uses a replaceable provider interface (`BedrockVisionProvider`, `RemoteHttpVisionProvider`, `UnconfiguredVisionProvider`). Low-confidence predictions abstain (`< 0.55`), duplicate uploads are suppressed via 64-bit perceptual dHash + spatial-temporal clustering, and EXIF metadata is scrubbed before private disk storage.
6. **Non-Mutating Synthetic Digital Twin:** `simulation_runs` enforces `CHECK (provenance = 'synthetic')` and `CHECK (is_simulated = true)` at the database level; simulations run in-memory over read snapshots and never touch live weather, passes, or stock.
7. **Human-in-the-Loop Command Authority:** Depot staging plans are marked `decision_status = "recommendation_only"`, and operational action transitions to `dispatched` or `closed` enforce commander/admin role checks, `human_approval_confirmed = true`, and optimistic `expected_version` locking (`409` on conflict).
8. **Immutable Hash-Chained Auditability:** Every security, operational, verification, visual intake, and AI invocation event is appended to `audit_ledger` under a PostgreSQL advisory lock (`pg_advisory_xact_lock`) and verifiable via `GET /api/v1/audit/verify`.
