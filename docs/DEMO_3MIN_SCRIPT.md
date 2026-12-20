# FROSTLINE — 3-Minute Demo Video & Slide Outline (Live AWS Edition)

**Target Duration:** `2:40 – 2:55` (strictly under `3:00` for WeMakeDevs × AWS Winter Hacks)  
**Live App URL:** `https://main.d1na9jv602rjjv.amplifyapp.com`  
**Live API URL:** `https://d2c7dyx2vccw15.cloudfront.net/api/v1/health`  
**GitHub Repo:** `https://github.com/soham1105-tech/Frostline`  
**Upload:** YouTube (`Public` or `Unlisted`) — test the link in an Incognito browser before submitting.

---

## Live Login Accounts (Password: `FrostlineDev#2026!`)

- **Villager:** `citizen@frostline.in` (`Tenzin Dorje`)
- **Field Officer:** `responder@frostline.in` (`Rigzin Namgyal`)
- **District Officer:** `commander@frostline.in` (`Meera Thakur`)

---

## 5-Slide Pitch Deck Outline (Use for Intro/Outro Overlays or PPT)

1. **Slide 1 — Title (5s):** **FROSTLINE** — *Winter Road & Village Safety for Lahaul-Spiti* · Built live on AWS Mumbai (`ap-south-1`).
2. **Slide 2 — The Problem (15s):** Snowstorms close Kunzum & Rohtang passes; villages lose signal; rumors mix with real closures; district HQ lacks real-time visibility.
3. **Slide 3 — One End-to-End Solution (10s):** Zero-signal citizen photo report → Encrypted AWS S3 → EventBridge → SQS → Officer check → 3D mountain rerouting → Live Bedrock Nova Lite summary → Human-approved dispatch.
4. **Slide 4 — Live AWS Architecture (15s):** AWS Amplify · CloudFront HTTPS · EC2 (`ap-south-1`, IAM role, zero static keys) · PostGIS 3.4 · S3 (`AES256`) · EventBridge · SQS + DLQ · Amazon Bedrock (`apac.amazon.nova-lite-v1:0`) + Strands Agents · AWS Open Data DEM (`13,824` terrain points).
5. **Slide 5 — Real-World Impact & Safety (10s):** English/Hindi/Bengali · Works offline on budget Android phones · AI **never** auto-dispatches rescue teams (human officer approval + SHA-256 tamper-evident audit ledger).

---

## Shot-by-Shot 3-Minute Video Script (`2:50`)

### `0:00 – 0:25` — The Problem & Live Site
- **Show:** Slide 1 → open `https://main.d1na9jv602rjjv.amplifyapp.com` (Sign In page showing `Online & Live`). Switch language `English → हिन्दी` briefly.
- **Say:**
  > "Every winter in Lahaul-Spiti, heavy snow closes mountain passes like Kunzum and cuts off villages with zero mobile signal. FROSTLINE is live on AWS Mumbai and keeps villagers, field officers, and district officers connected through one simple offline-to-command loop."

### `0:25 – 1:05` — Villager App: Live Free Map, Roads & Offline Reporting
- **Show:** Sign in as `citizen@frostline.in`.
  1. Scroll through **Alerts**: `112 / 1077 / 108` 1-tap helplines, live **Kunzum Pass (Closed)** status, and live **Lahaul-Spiti Road & Village Map** (switch **Terrain → Satellite**).
  2. Open DevTools → Network → **Offline**. Go to **Report** → submit a blocked-road report near Losar → show **`Saved on Phone`** badge (honest offline state).
  3. Toggle **Online** → report auto-syncs cleanly without duplicates.
  4. Show **My Reports** tracker.
- **Say:**
  > "Villagers see live road closures, real Himalayan satellite maps with live temperatures, and one-tap helplines. When signal disappears, reports are saved locally on the phone and sync automatically once network returns — never faking delivery."

### `1:05 – 1:50` — District Officer: Live 2D/3D Maps, Rerouting & Photos
- **Show:** Sign in as `commander@frostline.in`.
  1. Show `Weather: 9/9 updated`, `Closed Roads: 1/5`, and switch **2D Map** (**Satellite / Hills / Roads / Rain & Snow / My Location**).
  2. Click **3D View** → orbit the real **3D Mountain View** (built from AWS Open Data terrain data) showing snowline (`3444m`), Kunzum Pass (`4551m`), and closed red corridors.
  3. Click **Photos** tab → show the citizen's uploaded snow-blocked road photo stored privately in AWS S3 (EXIF stripped) with urgency breakdown and timeline.
- **Say:**
  > "District officers get real-time village risk, free multi-layer Himalayan maps with live weather, and an interactive 3D terrain view showing snow levels and closed passes. Citizen photos arrive securely stripped of private phone metadata."

### `1:50 – 2:30` — Live AWS Mumbai Pipeline + Amazon Bedrock Nova Lite
- **Show:** Click **Alerts** tab:
  1. Show **Live Backup & Alert Sync (`Connected (Mumbai)`)** — click **Sync Now** and point at the green sync confirmation (`Updates Handled` increments, `Failed: 0`).
  2. Click **Get Live Summary** → show **`Live Smart Summary`** (generated live by **Amazon Bedrock Nova Lite** + **Strands Agents**) separating verified facts, estimates, missing data, and human-approval requirement.
  3. *(Power move — 10 seconds):* Switch briefly to your AWS Console tab (`ap-south-1`) showing the real bucket `frostline-evidence-136467752701-ap-south-1`, EventBridge bus `frostline-events-prod`, and SQS queue `frostline-events-queue`!
- **Say:**
  > "Behind this simple interface runs real AWS Mumbai infrastructure: private S3 stores photos, PostgreSQL outbox publishes to EventBridge, events route into SQS with a dead-letter queue, and Amazon Bedrock Nova Lite with Strands Agents generates a grounded briefing citing only real data."

### `2:30 – 2:50` — Human Approval & Impact
- **Show:** Click **Approve & Send Team** on a task (or show completed task history) and click **Check Records** in the top bar (`Records Safe` SHA-256 chain!). End on Slide 5 with the live Amplify link & GitHub repo.
- **Say:**
  > "AI never dispatches rescue teams alone — an officer explicitly approves every action, and every step is sealed in a tamper-evident audit ledger. Try it live right now at our AWS Amplify link. Thank you!"

---

## Pre-Submission Checklist (Do Before Midnight IST)

- [ ] Record screen (`OBS` or `Win + G`, 1080p) following the `2:50` flow above.
- [ ] Upload to YouTube as **Unlisted** or **Public**, then open in **Incognito** to confirm it plays.
- [ ] Confirm GitHub repo `https://github.com/soham1105-tech/Frostline` is **Public**.
- [ ] Include **AI coding tools disclosure** in your Winter Hacks writeup (already in `README.md`).
- [ ] Rotate/delete the local `frostline-winterhacks-app` IAM access key after submission.
