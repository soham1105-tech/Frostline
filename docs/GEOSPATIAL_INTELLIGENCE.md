# FROSTLINE — Stage 7 Emergency Intelligence & Geospatial Risk Architecture

**Methodology Version:** `frostline-geospatial-intelligence-v1.0`  
**Deterministic & Offline-Capable:** Yes — 100% PostgreSQL/PostGIS + NetworkX (zero Bedrock/LLM dependency).  
**Human Governance Boundary:** All routes, risk zones, priority scores, and resource allocations are strictly `recommendation_only` with `requires_human_approval = true`. Automated logic never closes roads, declares incidents verified, or dispatches emergency resources.

---

## 1. Backend Intelligence Modules (`apps/api/src/frostline/intelligence/`)

| Module | Responsibility | Key Algorithms & Provenance Rules |
|---|---|---|
| [`routing.py`](../apps/api/src/frostline/intelligence/routing.py) | Road accessibility, detour planning & evacuation corridors | Uses `nx.shortest_simple_paths` over passability-filtered NetworkX road graphs (`geospatial/graph.py` with `exclude_segments` & `exclude_passes`). Ranks primary + up to 3 alternative corridors to district supply depot hubs & all-weather tunnel exits (`PASS-ATAL`). Computes elevation- and snowfall-adjusted convoy ETAs (`32 km/h` open, `18 km/h` restricted, `0.82×` >3,800 m, `0.78×` >10 cm snow) with explicit `assumptions`. |
| [`geospatial_risk.py`](../apps/api/src/frostline/intelligence/geospatial_risk.py) | PostGIS blocked-road detection & settlement risk zones | Executes PostGIS geodesic `ST_DWithin` / `ST_Distance` (3 km corridor scan + 10 km settlement radius) joining `road_segments`, `settlements`, `community_reports`, and `visual_incident_clusters`. Distinguishes `confirmed_blocked` (official pass/road closed), `confirmed_restricted`, and `suspected_blocked_unverified` (citizen/visual reports within 3 km; NEVER auto-mutates official road status). Population exposure strictly separates `verified_demographics`, `census_2011_fallback` (estimated), and `unavailable`. |
| [`prioritisation.py`](../apps/api/src/frostline/intelligence/prioritisation.py) | Unified deterministic incident classification & P0–P3 triage | Deterministic rule-based hazard classifier (`life_safety_rescue`, `avalanche_slide`, `corridor_blockage`, `infrastructure_failure`, `survival_shortage`, `severe_weather_hazard`) + 5-factor 0–100 score (`30%` hazard severity, `25%` geospatial disruption, `15%` verification/corroboration, `15%` population/vulnerability, `15%` recency/weather/survival urgency) across both text `CommunityReport` and `VisualIncidentCluster`. |
| [`allocation.py`](../apps/api/src/frostline/intelligence/allocation.py) | Multi-depot resource allocation recommendations | Combines `35%` survival runway urgency + `25%` nearby active incident severity + `25%` isolation & vulnerability + `15%` depot route distance efficiency. Allocates sequentially across primary & secondary reachable depots without double-booking and classifies `dispatch_mode` (`ground_convoy`, `detour_convoy`, `clearance_then_convoy`, `airlift_review_required`). |
| [`router.py`](../apps/api/src/frostline/intelligence/router.py) | Authenticated RBAC REST API (`/api/v1/intelligence`) | District-scoped responder/commander endpoints (`summary`, `routes/evacuation`, `incidents/prioritised`, `resource-allocation`) + Commander/Admin-only `POST .../recommendations/approve-draft` creating an `OPEN` operational action + SHA-256 `audit_ledger` entry + outbox event (separate explicit dispatch approval remains mandatory). |

---

## 2. Command Dashboard Visualisation (`apps/web/src/components/`)

- **[`HimalayanMap.tsx`](../apps/web/src/components/HimalayanMap.tsx):** Adds optional PostGIS composite risk-zone halos (`L.circle`), suspected unverified blocked-road warning overlays (amber dashed polylines), and live primary (`#0D0F0E`) vs. alternative detour (`#1D4ED8` dashed) evacuation route highlights.
- **[`GeospatialIntelligencePanel.tsx`](../apps/web/src/components/GeospatialIntelligencePanel.tsx) & [`CommanderOverview.tsx`](../apps/web/src/components/CommanderOverview.tsx):** Integrated 3-tab operational workspace (*Evacuation & Blocked Roads*, *Prioritised Emergencies P0–P3*, *Exposure & Resource Allocation*) with an *Avoid Suspected Blockages* toggle, 5-factor explainability cards, verified vs. unrecorded exposure badges, and Commander *Approve Draft* action creation.

---

## 3. Known Limitations & Explicit Assumptions

1. **Travel-Time Estimates:** Convoy ETAs use explicit Himalayan speed heuristics rather than live GPS traffic telemetry (which does not exist across most of Lahaul-Spiti).
2. **Sparse Verified Demographics:** Settlements without recorded `settlement_demographics` or Census 2011 values explicitly display `unavailable` / `Unrecorded` rather than fabricated headcounts.
3. **Unverified Road Blockages:** PostGIS 3 km report correlation surfaces `suspected_blocked_unverified` warnings for responder verification; official road closures remain exclusively human-verified.
4. **Offline Mode Behavior:** The live `/api/v1/intelligence` endpoints operate deterministically on local/cloud PostgreSQL + PostGIS with zero cloud AI dependency; browser-side offline fallback continues to rely on the Stage 3 downloadable District Offline Pack (`GET /api/v1/geo/districts/{code}/offline-pack`).
