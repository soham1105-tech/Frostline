# FROSTLINE — Winning 2:50 Demo Script (WeMakeDevs × AWS Winter Hacks)

**Total Runtime:** `2:45 – 2:55` (strictly under `3:00`) · **Word Count:** `~380 words` (calm, clear pace)  
**Golden Rule:** Judges watch 100+ videos with zero live call. **Show it working live + flash AWS Console `ap-south-1` on screen.**

---

## Before You Hit Record (60 Seconds)

Open **3 Chrome tabs** ready to switch cleanly (`Ctrl + Tab`):
1. **Tab 1:** `https://main.d1na9jv602rjjv.amplifyapp.com` — signed in as **Villager** (`citizen@frostline.in` / `FrostlineDev#2026!`) — keep DevTools Network tab open so you can click **Offline → Online** in 1 tap.
2. **Tab 2:** `https://main.d1na9jv602rjjv.amplifyapp.com` (Incognito/2nd window) — signed in as **District Officer** (`commander@frostline.in` / `FrostlineDev#2026!`) on **Map** tab.
3. **Tab 3:** **AWS Console (`ap-south-1` Mumbai)** showing `frostline-evidence-136467752701-ap-south-1` (S3) or EventBridge/SQS tab.

*(Bonus: Keep 1 real mountain snow-road photo ready on Desktop, and mute notifications.)*

---

## Teleprompter Script — Exact Timing, Clicks & Spoken Words

### `0:00 – 0:20` · THE HOOK *(Do NOT say "Hi everyone, today I built...")*
- **On Screen:** Start on Tab 2 **3D View** slowly orbiting Lahaul-Spiti mountains (`Kunzum Pass 4551m` red line, snowline `3444m`).
- **Say:**
  > "Last winter, when Kunzum Pass closed under snow, villages in Lahaul-Spiti lost roads and mobile signal at the same time. People couldn't call for help, and district officers couldn't tell rumors from real road closures. Meet **FROSTLINE** — live right now on AWS Mumbai — built so one villager with zero signal can still reach rescue in minutes."

---

### `0:20 – 0:55` · THE VILLAGER (Offline-First + Real-World Simplicity)
- **On Screen:** Switch to **Tab 1 (Villager)**.
  - Point at `112 / 1077 / 108` helplines + **Kunzum Pass: Closed** + switch map **`Terrain → Satellite`**.
  - Briefly toggle **English → हिन्दी** and back to **English** *(3 seconds!)*.
  - Toggle DevTools Network **`Offline`** → tap **Report** → submit `"Heavy snow blocking road near Losar"` → point to **`Saved on Phone`**.
  - Toggle Network back **`Online`** → show it auto-sync!
- **Say:**
  > "A villager opens FROSTLINE in English, Hindi, or Bengali on a regular Android phone. Right away they see one-tap helplines, real satellite maps with live village temperatures, and which mountain pass is closed. When mobile signal dies completely — watch this — the report saves safely on the phone instead of failing or faking delivery. The moment signal returns, it syncs automatically with zero duplicates."

---

### `0:55 – 1:35` · THE DISTRICT OFFICER (2D/3D Maps + Direct Contact + S3 Photos)
- **On Screen:** Switch to **Tab 2 (District Officer)**.
  - On **Map**, show **`Weather: 9/9 updated`** → click **Losar** (`58/100` risk) → click **`3D View`** for 5 seconds.
  - Click **`Photos`** tab → show the citizen's uploaded snow-road photo (private metadata stripped).
  - Click **`Alerts`** → scroll to **`Contact Citizens in Your Area`** → click **`Message`** on a report (or type `"Stay indoors, team checking Kunzum Pass"` → click **`Send`**).
- **Say:**
  > "Instantly, the District Officer sees live risk for all nine villages on free multi-layer maps and an elevation-true 3D Himalayan terrain board built from AWS Open Data. Citizen photos arrive in the Photos tab with private phone details stripped automatically. And officers can message citizens directly — or broadcast a warning to the whole valley — in real time."

---

### `1:35 – 2:20` · REAL LIVE AWS PROOF (The Winning Segment!)
- **On Screen:**
  - Stay on **Alerts** tab → point at **`Live Backup & Alert Sync · Connected (Mumbai)`** → click **`Sync Now`** (show green confirmation + `Failed: 0`).
  - Click **`Get Live Summary`** → wait ~5 seconds → read the first line of **`Live Smart Summary`** showing real live data!
  - **Switch to Tab 3 (AWS Console `ap-south-1` Mumbai)** for 10 full seconds showing the real S3 bucket (`frostline-evidence-136467752701-ap-south-1`), EventBridge bus (`frostline-events-prod`), and SQS queue (`frostline-events-queue`).
- **Say:**
  > "This isn't a mockup — it's running live in AWS Mumbai. When a photo or report comes in, our EC2 server using an IAM role with zero static keys stores evidence in private encrypted **S3**, pushes events through **EventBridge** into **SQS with a dead-letter queue**, and serves the web app through **AWS Amplify and CloudFront HTTPS**. Clicking **Get Live Summary** invokes **Amazon Bedrock Nova Lite** via **Strands Agents** — grounding every sentence in real weather, closed passes, and missing-data warnings."

---

### `2:20 – 2:50` · HUMAN SAFETY + STRONG CLOSE
- **On Screen:** Switch back to **Tab 2**.
  - Point at `"An officer must always approve before sending a rescue team or closing a road."`
  - Click **`Check Records`** in the top bar (show **`Records Safe`**!).
  - Flash the **Sign In** page / **`Create Account`** dropdown showing `Citizen / Responder / Commander` — so judges know they can test every role themselves right now!
- **Say:**
  > "One rule never changes: AI never dispatches rescue teams on its own. A human officer always approves, and every action is sealed in a tamper-evident audit chain. You can try all three roles live right now at our AWS Amplify link using the account-type dropdown. One mountain pass, zero signal, one unbroken loop — **FROSTLINE**. Thank you."

---

## Upload Checklist (Takes 5 Minutes)
- [ ] Keep duration **`2:40 – 2:55`** (never `3:01`!).
- [ ] Upload to YouTube as **Unlisted** or **Public** — open the link in **Incognito** to verify playback.
- [ ] Paste these in your Winter Hacks submission writeup:
  - **Live App:** `https://main.d1na9jv602rjjv.amplifyapp.com`
  - **GitHub:** `https://github.com/soham1105-tech/Frostline`
  - **AI Tool Disclosure:** Google Antigravity (Gemini) *(also listed in `README.md`)*
- [ ] After submitting, delete/rotate the local `frostline-winterhacks-app` IAM access key in AWS IAM Console.
