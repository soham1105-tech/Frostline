# FROSTLINE — AWS WinterHacks Live Competition Demonstration Script

**Duration:** 6 minutes  
**Operational Scenario:** Severe Himalayan Winter Blizzard isolating **Losar** (`LS-LOSAR`, `4,085 m`, Spiti Valley) in **Lahaul-Spiti (`IN-HP-LS`)**  
**Key Thesis:** *Deterministic life-safety intelligence that never fabricates data, works genuinely offline on affordable Android phones, scales cleanly on AWS Mumbai (`ap-south-1`), and keeps human commanders in strict command authority.*

---

## 0. Pre-Demo Local Setup (2 minutes before judging)

```bash
# 1. Start PostgreSQL 16 + PostGIS 3.4
docker compose -f docker/docker-compose.yml up -d --wait

# 2. Apply all 9 migrations & start FastAPI backend
cd apps/api
uv run alembic upgrade head
uv run uvicorn frostline.main:app --host 127.0.0.1 --port 8000

# 3. In a second terminal, start the React PWA
cd apps/web
npm run dev
```

Demo accounts (local dev DB `frostline`, password `FrostlineDev#2026!`):
- **Citizen:** `citizen@frostline.in`
- **Field Responder:** `responder@frostline.in`
- **District Commander:** `commander@frostline.in`

---

## Scenario 1 — Citizen Offline-First SOS & District Offline Pack (1 min)
1. Sign in as **`citizen@frostline.in`** (switch language toggle cleanly between **English**, **हिन्दी**, and **বাংলা** to show India-first accessibility on a mobile viewport `390×844`).
2. Click **Download District Offline Pack** (`GET /api/v1/geo/districts/IN-HP-LS/offline-pack`) — show SHA-256 checksummed settlements, roads, verified emergency numbers (`112`, `1077`, `1070`, `108`), and cached Esri Topo tiles.
3. Toggle Chrome DevTools **Network → Offline**.
4. Submit an **Emergency Assistance** report (or **Snap-Report** hazard photo with GPS consent) for Losar (`"Elderly resident trapped with hypothermia"`).
   - **Expected outcome:** Report displays **`LOCAL ONLY` → `QUEUED`** in IndexedDB (`DB_VERSION = 3`). FROSTLINE **never** falsely marks an SOS as delivered while offline.
5. Re-enable **Network → Online**.
   - **Expected outcome:** Multi-tab Web Lock + exponential backoff sync automatically submits with UUIDv4 `Idempotency-Key` and transitions cleanly to **`SERVER RECEIVED`** (replaying the exact same key returns `idempotent_replay: true`, zero duplicates).

---

## Scenario 2 — Field Responder Outdoor Console & Pass Closure (1 min)
1. Sign in as **`responder@frostline.in`**.
2. Open the high-contrast gloved-hand **Responder Workspace** (≥ 48 px controls, Light Theme Sepal Green L447 `#82856C` for snow-glare sunlight readability).
3. Verify the citizen's SOS report (**`Verify`** → promotes provenance from `estimated` to `verified` with optimistic `expected_version` locking) and mark **Kunzum Pass (`PASS-KUNZUM`)** as **`Closed`** (`PATCH /api/v1/geo/passes/PASS-KUNZUM/status`).
   - **Expected outcome:** PostgreSQL commits the status update + immutable SHA-256 `audit_ledger` entry + `domain_outbox_events` row atomically in one transaction and pushes a real-time **Operational SSE** update to connected Commanders.

---

## Scenario 3 — Command Centre: 2D PostGIS Risk Map + Real 3D Himalayan Terrain Digital Twin (1.5 min)
1. Sign in as **`commander@frostline.in`**.
2. On the **2D Topographic Map**, highlight:
   - **PostGIS Risk Zone Halos** around settlements (`10 km` incident density + isolation score).
   - **Suspected vs. Confirmed Blocked Roads** (`3 km` PostGIS `ST_DWithin` corridor detection — unverified citizen blockages render as amber dashed warnings and NEVER auto-close official roads).
   - **Primary (`#0D0F0E`) & Alternative (`#1D4ED8` dashed) Evacuation Corridors** calculated live via NetworkX `shortest_simple_paths`. Toggle **Avoid Suspected Blockages** to show Losar rerouting or escalating to **`Airlift / BRO Clearance Required`**.
3. Switch the map toggle to **3D Terrain**:
   - **Expected outcome:** Lazy-loaded Three.js renders `96 × 144 = 13,824` verified elevation vertices from **Registry of Open Data on AWS (Terrarium DEM)** (`820–6,559 m`), draped 3D corridors, and live/simulated freezing-level snowline.

---

## Scenario 4 — Prioritised Triage, Multi-Depot Allocation & Human Command Approval (1.5 min)
1. In the **Geospatial Risk, Evacuation & Actionable Intelligence** panel:
   - Open **Prioritised Emergencies (P0–P3)**: show the verified hypothermia SOS ranked `#1` with all 5 transparent weighted factor cards (zero black-box LLM scoring).
   - Open **Exposure & Resource Allocation**: show verified demographics vs. honestly marked `Unrecorded` settlements (zero fabricated headcounts), and multi-depot sequential staging (`DEPOT-KAZA` + `DEPOT-KEYLONG` fallback).
   - Click **Approve Draft** (`POST /api/v1/intelligence/districts/IN-HP-LS/recommendations/approve-draft`).
   - **Expected outcome:** Creates an **`OPEN`** operational action with immutable audit entry — separate explicit Commander dispatch approval (`human_approval_confirmed: true`) remains mandatory through the 5-stage lifecycle (`open → acknowledged → dispatched → verified → closed`).

---

## Scenario 5 — Hardened FROSTLINE AI (Amazon Bedrock + Strands Agents) & Deterministic Fallback (1 min)
1. Open the **FROSTLINE AI Intelligence** tab.
2. Point out the honest **`Amazon Bedrock Unconfigured`** badge (without AWS credentials, FROSTLINE never hallucinates fake AI chat replies).
3. Click **Situation Brief** (`POST /api/v1/agent/districts/IN-HP-LS/situation-brief`):
   - **Expected outcome:** Immediately returns a structured **`Deterministic Fallback (agent_unconfigured)`** brief separating **Verified Facts & Forecasts**, **Deterministic Estimates**, **Missing / Stale Data**, and **Commander Recommendations (Human Approval Mandatory)**.
4. Show **Audit Ledger Verify** (`GET /api/v1/audit/verify` → `valid: true`) and highlight the synthesized **118-resource AWS CDK (`ap-south-1`)** architecture (`ECS Fargate + WAFv2 ALB`, `3` container-packaged Lambda workers via `Dockerfile.lambda`, `RDS PostGIS`, `S3 SSE-KMS`, `EventBridge/SQS/Step Functions`, `GitHub OIDC`).
