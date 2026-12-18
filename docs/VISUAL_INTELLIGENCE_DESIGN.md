# FROSTLINE Visual Emergency Intelligence — Architecture, Model Benchmark & Governance Design

**Capability:** FROSTLINE Visual Emergency Intelligence — *Snap. Detect. Assess. Respond.*  
**Scope:** End-to-end visual incident capture, replaceable computer vision classification, PostGIS + NetworkX geospatial consequence modeling, explainable 0–100 criticality scoring, spatial-temporal + perceptual convergence clustering, offline-first photo outbox, and human-governed Command Centre workflow.

---

## 1. Existing Architecture Assessment

FROSTLINE (Phases 1–7) already provides a strong, tested production spine that this capability extends cleanly without rewriting any existing module:

| Existing Module | Reusable Capability | Integration Point for Visual Intelligence |
|---|---|---|
| `frostline.geospatial` | PostGIS `settlements` (9), `mountain_passes` (5), `road_segments` (13 geodesic `LINESTRING`s), `supply_depots` (3) + NetworkX `build_road_graph()` & `analyze_district_connectivity()` | Nearest-corridor geodesic matching (`ST_Distance`), hypothetical edge removal to quantify disruption, cut-edge detection, detour distance, and depot reachability delta |
| `frostline.weather` | Open-Meteo elevation-aware forecasts (`observation_type='model_forecast'`), `get_latest_snapshot_map()`, freshness (`fresh`/`stale`/`expired`/`unavailable`) | Weather escalation scoring with strict freshness-based confidence penalties |
| `frostline.resources` | Verified `SettlementDemographics` & `SettlementInventory`, survival burn-rate engine | Vulnerable population exposure & shortest supply runway for affected settlements (explicit `missing_inputs` when unrecorded) |
| `frostline.operations` | Deduplicated `operational_alerts` + 5-stage human-approved `operational_actions` (`open → acknowledged → dispatched → verified → closed`) | Human responders/commanders explicitly verify visual incidents and optionally create operational actions through existing approval gates |
| `frostline.auth` & `frostline.audit` | Argon2id + JWT + rotating refresh, 4-role RBAC, `assert_district_scope`, SHA-256 hash-chained `audit_ledger`, sliding-window rate limiter | Secure authenticated photo access, district isolation, immutable audit trail on every upload, classification, verification, and escalation |
| `apps/web/src/lib/offlineOutbox.ts` | Persistent IndexedDB (`idb`) outbox with UUIDv4 `Idempotency-Key`, exponential backoff, restart recovery, and conflict states | Extended (`DB_VERSION = 2`) with a `visual_outbox` store persisting client-compressed JPEG blobs + GPS metadata offline until connectivity returns |

---

## 2. Pretrained Computer Vision Model Comparison & Recommendation

> **Honest Model-Readiness Statement:** No open-source pretrained computer vision model is clinically or operationally validated on high-altitude Himalayan winter disasters (Lahaul-Spiti snowdrifts, glacial rockfalls, avalanche runouts, culvert washouts). Generic models can confuse normal snow cover with road-blocking snowdrifts or shadows with rockfalls. Therefore, AI classification is **strictly advisory (`provenance='estimated'`)**, enforces explicit **abstention on low confidence**, and is never treated as a verified incident.

### Candidate Model Benchmark

| Model Option | Zero-Shot Himalayan Hazard Reasoning | Offline / Edge Feasibility | Latency & Infra Cost | Calibration & Abstention | Fine-Tuning Path |
|---|---|---|---|---|---|
| **1. Amazon Bedrock Multimodal Vision (`Claude 3.5 Sonnet` / `Amazon Nova Lite` via Converse API)** | **High** — strong contextual reasoning (distinguishes buried road vs. ambient snow, damaged bridge span vs. intact crossing) + structured visual indicators | Requires AWS connectivity (`ap-south-1`) | ~1.5–4.0s API call; pay-per-image, **zero GPU hosting** | Explicit structured JSON confidence + abstention threshold (`< 0.55`) | Prompt refinement + few-shot exemplars; distill to local model later |
| **2. Open-Weights Zero-Shot SigLIP / OpenCLIP (`google/siglip-so400m-patch14-384` ONNX)** | **Moderate** — decent broad hazard separation (`fire_smoke`, `flooding`), weaker on subtle structural/bridge damage | Runs fully offline on CPU/ONNX (~800 MB–1.6 GB weights) | ~300–900 ms CPU | Cosine similarity logits require temperature calibration on local validation set | **Best foundation encoder** for LoRA / linear-probe fine-tuning |
| **3. Fine-Tuned ConvNeXt-Small / DINOv2 / YOLOv8 (CrisisMMD + Local Himalayan Dataset)** | **Low out-of-box** (CrisisMMD is largely tropical/urban floods & hurricanes); **Highest after domain fine-tuning** | Fully offline (<200 MB ONNX) | <150 ms CPU | Temperature-scaled softmax + OOD entropy rejection | Requires ≥1,500–3,000 locally verified Himalayan photographs |

### Recommended Architecture (Replaceable Provider + Active-Learning Dataset Pipeline)
1. **Pluggable `VisionClassifierProvider` interface (`apps/api/src/frostline/vision/classifier.py`)** supporting 8 canonical classes:
   `snow_blocked_road`, `landslide_rockfall`, `avalanche_debris`, `damaged_bridge_infrastructure`, `flooding`, `fire_smoke`, `damaged_water_infrastructure`, `other_unknown`.
2. **Primary Cloud Provider (`BedrockVisionProvider`):** Uses existing `boto3` Converse API in `ap-south-1` when AWS credentials are present. Receives **only the sanitized JPEG bytes + fixed system rubric** (citizen text is NEVER passed to the vision prompt, eliminating text prompt-injection against the classifier).
3. **Self-Hosted Model Adapter (`RemoteHttpVisionProvider`):** Drops in any local ONNX/SigLIP/fine-tuned ConvNeXt service via `FROSTLINE_VISION_ENDPOINT_URL` with identical response contract.
4. **Honest Unconfigured Degradation (`UnconfiguredVisionProvider`):** When neither AWS credentials nor an inference endpoint is configured, explicitly returns `inference_status='unconfigured'`, `abstained=true`, `predicted_category='other_unknown'`, `confidence=0.0` — **never fabricates AI predictions**.
5. **Local Himalayan Dataset & Fine-Tuning Path:** Every human responder verification captures `verified_category` alongside the sanitized image hash and AI prediction (`visual_reports`), plus an RBAC-protected manifest export (`GET /api/v1/visual/dataset-export`) to train and benchmark a domain-specific SigLIP/ConvNeXt model on verified Lahaul-Spiti data.

---

## 3. Database & API Design

### New Alembic Migration (`20261217_0007_visual_emergency_intelligence`)
Two new PostGIS tables preserving all existing tables untouched:

1. **`visual_incident_clusters`**:
   - Spatial-temporal convergence group (`id`, `district_code`, `centroid_lat`, `centroid_lon`, `centroid_geom`, `primary_category`, `verification_status`, `provenance`, `report_count`, `independent_corroboration_count`, `duplicate_count`, `max_criticality_score`, `priority_level`, `nearest_road_segment_code`, `affected_settlement_codes` JSONB, `assigned_responder_id`, `linked_action_id`, `evolution_history` JSONB, `version`, `created_at`, `updated_at`).
2. **`visual_reports`**:
   - Individual citizen/responder photo submission (`id`, `cluster_id`, `district_code`, `settlement_code`, `reporter_user_id`, `idempotency_key` unique per user, `latitude`, `longitude`, `gps_accuracy_m`, `gps_permission_granted`, `captured_at`, `citizen_description`, `citizen_category`, `image_storage_key`, `image_sha256`, `image_dhash`, `image_mime_type`, `image_size_bytes`, `image_width`, `image_height`, `retention_expires_at`, `ai_inference_status`, `ai_predicted_category`, `ai_confidence`, `ai_secondary_categories` JSONB, `ai_visual_evidence` JSONB, `ai_model_name`, `ai_model_version`, `ai_inferred_at`, `ai_abstained`, `ai_uncertainty_reason`, `is_probable_duplicate`, `duplicate_reason`, `duplicate_of_report_id`, `geospatial_assessment` JSONB, `criticality_score`, `priority_level`, `criticality_confidence`, `criticality_insufficient_data`, `criticality_breakdown` JSONB, `verification_status`, `verified_category`, `provenance`, `verified_by_user_id`, `verified_at`, `verification_notes`, `version`, `created_at`, `updated_at`).

### REST API Endpoints (`/api/v1/visual`)
- `GET /api/v1/visual/status` — Vision provider readiness (`configured` / `unconfigured`), active model name/version, taxonomy, and provisional criticality weights.
- `POST /api/v1/visual/reports` — Multipart photo + GPS + timestamp + optional description with `Idempotency-Key` header (exact replay returns `200` + `idempotent_replay=true`). Sanitizes image, runs CV provider, computes PostGIS+NetworkX consequences, computes 0–100 criticality, converges into cluster, logs audit entry. Always persists as `verification_status='unverified'`, `provenance='estimated'`.
- `GET /api/v1/visual/districts/{district_code}/clusters` — Prioritized visual incident clusters with individual reports, corroboration counts, criticality explanations, and evolution history.
- `GET /api/v1/visual/reports/{report_id}` — Detailed single visual incident report.
- `GET /api/v1/visual/reports/{report_id}/image` — Authenticated, RBAC & district-scoped sanitized JPEG stream (`Cache-Control: private, max-age=300`).
- `POST /api/v1/visual/reports/{report_id}/verify` — Responder/Commander/Admin human verification (`responder_verified` / `rejected`, optional `verified_category` ground-truth label, optimistic `expected_version` locking, optional `create_action` handoff — never automatic!).
- `POST /api/v1/visual/clusters/{cluster_id}/assign` — Assigns a district responder and records cluster evolution history.
- `GET /api/v1/visual/dataset-export` — Commander/Admin export of human-verified, privacy-stripped training labels for future Himalayan CV fine-tuning.

---

## 4. Explainable Incident Criticality Methodology (`frostline-visual-criticality-v1.0`)

Provisional decision-support score (`0–100`, `provisional_decision_support = true`, `clinically_validated = false`):

| Factor | Weight | Deterministic Inputs | Missing-Data / Uncertainty Behavior |
|---|---|---|---|
| **Visual Hazard Severity** | **25%** | Hazard severity prior (`avalanche_debris`: 95, `damaged_bridge_infrastructure`: 90, `fire_smoke`: 88, `landslide_rockfall`: 82, `flooding`: 80, `snow_blocked_road`: 72, `damaged_water_infrastructure`: 70, `other_unknown`: 30) modulated by AI confidence (or citizen category at 0.45 cap when AI abstained/unconfigured) | Abstention or unconfigured AI adds `-0.22` confidence penalty and explicit limitation |
| **Population Exposure** | **20%** | Verified total & vulnerable residents across affected settlements (`SettlementDemographics`) | `0` score + `-0.20` confidence penalty + `missing_inputs` when unrecorded (never invented) |
| **Road-Network Disruption** | **25%** | PostGIS corridor match + NetworkX removal of nearest road segment (bridge edge, newly isolated settlements, alternative route loss, detour km) | Off-corridor (>5 km) or poor GPS (`>250 m`) adds explicit confidence penalty |
| **Weather Escalation** | **15%** | Open-Meteo 24h snowfall, min temperature, wind gusts for nearest/affected settlement | Missing/stale/expired forecast reduces confidence; never fabricated |
| **Resource Accessibility** | **15%** | Depot reachability loss & minimum Days of Supply Remaining (`SettlementInventory`) across affected settlements | Unrecorded stock adds `-0.15` confidence penalty and `missing_inputs` |

**Provisional Priority Bands:** `P0` (`>= 75`, Life-Threatening) · `P1` (`>= 55`, Critical) · `P2` (`>= 30`, Urgent) · `P3` (`< 30`, Routine). Flagged `insufficient_data = true` when overall confidence `< 0.35`.

---

## 5. Security, Privacy & Governance Assessment

1. **Strict Human Governance Boundary:** AI classification NEVER promotes a report to `verified`, NEVER closes a road segment/pass, NEVER dispatches responders, and NEVER issues evacuation orders.
2. **Malicious File & Decompression-Bomb Defense:** Strict 5 MB upload cap, allowed MIME check, Pillow `Image.MAX_IMAGE_PIXELS` cap (`16_000_000`), `Image.verify()` + full pixel decode + re-encoding to clean JPEG (`max 1600px`) — neutralizes polyglot files, SVG/HTML XSS payloads, and zip/decompression bombs.
3. **Privacy & EXIF Scrubbing:** Re-encoding strips all camera EXIF, maker notes, serial numbers, and raw embedded tags; GPS coordinates are captured **only with explicit browser permission** and stored separately with accuracy metadata; `retention_expires_at` (`90 days` default) supports automated lifecycle cleanup.
4. **Access Control & Rate Limiting:** Image bytes are served ONLY through RBAC + district-scoped `GET /api/v1/visual/reports/{id}/image`; uploads enforce per-user sliding-window rate limits; citizen descriptions are never injected into the CV model prompt; every upload, verification, and assignment appends to the SHA-256 `audit_ledger`.

---

## 6. Incremental Implementation Plan
1. **Dependencies & Migration:** Add `pillow` and `python-multipart`; create Alembic migration `20261217_0007`.
2. **Vision Core Services:** Image sanitizer/dHash storage, pluggable `VisionClassifierProvider` (`BedrockVisionProvider`, `RemoteHttpVisionProvider`, `UnconfiguredVisionProvider`), PostGIS+NetworkX consequence engine, deterministic 0–100 criticality engine, and spatial-temporal + perceptual convergence clusterer.
3. **API & RBAC Router:** Register `/api/v1/visual/*` endpoints, rate limiting, audit logging, and district guards.
4. **Frontend Citizen Snap-Report & Offline Photo Outbox:** Extend IndexedDB outbox (`visual_outbox`) with client-side canvas image compression, explicit GPS capture + accuracy display, instant camera/photo upload, and offline retry/sync.
5. **Frontend Command Centre Visual Incident Workspace:** Dedicated Light-Theme Alpine Field Intelligence workspace showing incident photos, AI classification + abstention badges, criticality factor breakdown, affected settlement graph, road disruption consequences, weather context, community corroboration vs. duplicate count, and responder verification/assignment controls.
6. **Comprehensive TDD & Visual Audit:** Backend pytest covering model failures/unconfigured/abstention, malicious files, inaccurate GPS, duplicate suppression, missing data, RBAC/cross-district denial, and verification workflow; frontend vitest covering offline photo queuing/recovery and UI states; live multi-viewport screenshot check.
