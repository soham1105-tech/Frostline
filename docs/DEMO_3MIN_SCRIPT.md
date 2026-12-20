# FROSTLINE — Three-Minute Winter Hacks Demo Recording Script

**Target Duration:** `2:45–2:55` (strictly under `3:00` for WeMakeDevs × AWS Winter Hacks)  
**Upload:** YouTube (`Public` or `Unlisted`) — verify link opens in a signed-out / Incognito browser before submitting.

---

## Pre-Recording Setup (2 Minutes Before Recording)

1. Start PostgreSQL + PostGIS and LocalStack (`S3`, `KMS`, `EventBridge`, `SQS + DLQ`):
   ```powershell
   docker compose -f docker/docker-compose.yml up -d
   cd apps/api; uv run python ../../scripts/bootstrap_localstack.py
   ```
2. Start FROSTLINE FastAPI connected to LocalStack on `http://127.0.0.1:8088` and Vite frontend on `http://localhost:5175`.
3. Open **two clean Chrome windows** side by side (or 2 browser profiles):
   - **Window A (Mobile ~390px or left half):** `http://localhost:5175` logged in as Citizen (`citizen@frostline.in` / `FrostlineDev#2026!`)
   - **Window B (Desktop right half):** `http://localhost:5175` logged in as District Officer (`commander@frostline.in` / `FrostlineDev#2026!`) — keep Field Officer credentials (`responder@frostline.in`) handy if showing role switch.
4. Prepare one sample mountain snow road photo on your desktop for the Photo Report upload.
5. Set browser zoom to `100%`, close extra tabs, and mute system notifications.

---

## Shot-by-Shot Script (2:50 Total)

### `0:00 – 0:25` — The Real Himalayan Winter Problem
- **On Screen:** Landing page (`http://localhost:5175`) showing the clean 3-step overview + switch language briefly `English → हिन्दी` and back.
- **Voiceover:**
  > "Every winter in Lahaul-Spiti, Himachal Pradesh, heavy snowfall closes high mountain passes like Kunzum and Rohtang, cutting off remote villages with zero mobile signal. Communities can't report emergencies, and district officers don't know which villages will run out of food or heating fuel first. That's why we built **FROSTLINE** — an offline-first winter disaster intelligence platform built for everyday Indian citizens and powered by AWS."

### `0:25 – 1:00` — Citizen Offline Reporting & Local Photo Snap
- **Exact Actions (Citizen Window):**
  1. Show Citizen Home: **1-Tap Emergency Numbers (`112 / 1077 / 108`)**, **Live Road & Pass Status**, and **Save Village Info for No-Network Use**.
  2. Open DevTools → Network → toggle **Offline** (orange `No Internet` pill appears immediately!).
  3. Go to **Report** → **Text** tab → tap the big **Blocked Road / Heavy Snow** visual tile → select **Losar** → type `"Snowdrift blocking road near Losar bridge"` → tap **Send Report**.
  4. Point at the **Saved on This Phone** queue (`Saved on Phone` badge — never fakes server delivery!).
  5. Toggle Network back **Online** → watch it auto-sync (`Sent`) with zero duplicates!
  6. Switch to **Photo** mode → attach a snow road photo → tap **Use Nearest Village Location** → tap **Send Photo Report** (uploads straight to **LocalStack S3 with SSE-KMS**!).
- **Expected Result:** Offline report syncs cleanly upon reconnection; photo report returns `201` and is stored in S3.
- **Voiceover:**
  > "A villager on a budget Android phone gets one-tap helplines, live road status, and Hindi or Bengali support. Even when mobile network drops completely, FROSTLINE saves reports safely in IndexedDB on the phone and syncs automatically once signal returns — and photo reports strip private phone metadata and upload directly to encrypted S3 storage."

### `1:00 – 1:35` — Real-Time Verification & Live Dashboard Sync
- **Exact Actions:**
  1. In **District Officer / Field Officer** window → open **Photos** tab → show the citizen's uploaded snow road photograph loaded straight from S3 → click **Verify Incident**.
  2. Go to **Alerts & Work** → click red **Closed** on **Kunzum Pass**.
  3. Point directly to the **Citizen Window** — the green **`Live update: Kunzum Pass road is now Closed`** banner pops up automatically and Kunzum Pass flips to red **Closed** in real time via SSE!
- **Expected Result:** Zero page refreshes; SSE pushes live road status to Citizen and recalculates District Officer routes immediately.
- **Voiceover:**
  > "Officers never act blindly on unverified posts. A field officer inspects the S3-stored photograph, confirms the blockage, and closes Kunzum Pass. Instantly, our Server-Sent Events stream pushes that verified closure in real time to every citizen's phone and to the district command centre."

### `1:35 – 2:10` — Affected Villages, Safe Exit Routes, 3D Terrain & Supplies
- **Exact Actions (District Officer → Map & Supplies & Storm Test):**
  1. On **Map** tab: click **Losar** → show **Cut-Off Risk** + **Safe Exit Routes** recalculated via NetworkX (`Via: Losar → Kaza`) and **Blocked & Reported Roads** detected via PostGIS.
  2. Click **3D View** → orbit the real elevation-true **3D Mountain View** built from **AWS Registry of Open Data (Terrarium SRTM/ALOS DEM)** (`13,824` elevation vertices) showing snowline and closed pass markers.
  3. Open **Supplies** tab → show village cut-off risk, days of stock left, and suggested supply plan from Kaza depot.
- **Voiceover:**
  > "Our PostGIS and NetworkX engine automatically finds blocked roads, calculates safe alternate evacuation routes around Kunzum Pass, and visualizes the entire valley on an elevation-true 3D Himalayan terrain board built from the AWS Registry of Open Data — while ranking village food and fuel needs."

### `2:10 – 2:40` — Genuine AWS Architecture Running Live
- **Exact Actions:**
  1. On **Alerts & Work**, scroll to the **AWS Storage & Event Pipeline** card showing **LocalStack AWS**:
     - **S3 Photo Storage:** `Connected` (`frostline-evidence-local`, live object count)
     - **EventBridge Bus:** `Connected` (`frostline-events-local`, `1` active rule)
     - **SQS Queue & DLQ:** `Connected`
     - **Worker Processed:** live count of duplicate-safe events!
  2. Click **Process Queue Now** → show the confirmation banner (`published X event(s), processed Y SQS message(s)`).
  3. Switch to **Helper** tab → click **Quick District Summary** → point out the honest **`Standard Summary (Works Offline)`** label (when live Amazon Bedrock credentials aren't attached) backed by our **Strands Agents** read-only tools and strict **Officer Approval Needed** guardrails.
- **Voiceover:**
  > "Here is AWS running live through real AWS SDK calls against LocalStack: sanitized photos land in private KMS-encrypted S3, PostgreSQL outbox transactions publish to Amazon EventBridge, rules route into SQS with a dead-letter queue, and our idempotent Python worker processes events without duplicates. On the AI side, we integrate AWS Strands Agents with Amazon Bedrock — and when cloud credentials aren't connected, it never fakes AI answers and degrades honestly to a deterministic summary. We also ship a full 118-resource AWS CDK stack for Mumbai (`ap-south-1`)."

### `2:40 – 3:00` — Human Commander Approval & Closing Impact
- **Exact Actions:**
  1. On **Alerts & Work** (or **Safe Routes → Add to Task List**): click **Approve & Send Team** on a Losar supply dispatch task (showing mandatory human approval before dispatch) and click **Check Records** in the top bar (`Records Safe (N)` SHA-256 audit chain verified!).
- **Voiceover:**
  > "Crucially, AI never dispatches rescue teams on its own — a human district officer explicitly approves every dispatch, and every decision is locked into a tamper-evident SHA-256 audit ledger. FROSTLINE works offline, updates in real time, and keeps Himalayan villages safer through winter. Thank you!"

---

## Fallback Instructions (If Anything Glitches While Recording)
- **If LocalStack container stops:** Run `docker compose -f docker/docker-compose.yml up -d localstack` then `cd apps/api; uv run python ../../scripts/bootstrap_localstack.py`.
- **If map tiles load slowly on mobile hotspot:** Switch the Leaflet layer control (top-right of 2D map) or show the **3D View** (uses cached local DEM JSON, needs zero external tile fetches).
- **If Open-Meteo weather shows old timestamps:** Click **Update Weather** once before recording starts.
