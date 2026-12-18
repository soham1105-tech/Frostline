# FROSTLINE — ALPINE FIELD INTELLIGENCE Design System

**Art Direction:** Alpine Field Intelligence  
**Theme Policy:** **LIGHT THEME ONLY** (zero dark mode — designed for Himalayan glare and affordable Android LCD/IPS displays in bright daylight).  
**Craft Benchmarks:** Apple iOS clarity and tactile restraint, Survey-of-India topographic cartography, professional outdoor navigation instruments, and editorial newsroom typography.

---

## 1. Verified Color System (WCAG 2.2 AA Light Surfaces)

Sepal Green L447 is our signature brand anchor and is applied **strategically** (brand emblem, Survey-of-India elevation contours, active indicators, hairline rules) — never flooding every surface.

| Role | Token | Hex | RGB | Contrast / Usage |
|---|---|---|---|---|
| **Sepal Green L447** | `sepal.DEFAULT` | `#82856C` | `rgb(130, 133, 108)` | Verified Tikkurila L447 Sepal — brand mark, topographic contours, active borders, watch bars |
| **Sepal Soft** | `sepal.soft` | `#EFF0E9` | `rgb(239, 240, 233)` | Active nav pills, calm metadata tags, selection highlights |
| **Sepal Rule** | `sepal.rule` | `#C8CCB8` | `rgb(200, 204, 184)` | Dashed empty states, structural hover borders |
| **Sepal Deep Ink** | `sepal.ink` | `#404334` | `rgb(64, 67, 52)` | WCAG AA (8.5:1 on white) brand copy, eyebrow labels, icons |
| **Primary CTA Black** | `#0D0F0E` | `#0D0F0E` | `rgb(13, 15, 14)` | Solid black primary buttons (`PrimaryButton`) with `#FFFFFF` text (~19:1) |
| **Canvas Ground** | `canvas.ground` | `#F7F6F2` | `rgb(247, 246, 242)` | Warm alpine stone page canvas |
| **Canvas Card** | `canvas.card` | `#FFFFFF` | `rgb(255, 255, 255)` | Elevated instrument surfaces with `1px solid #E2E0D8` hairlines |
| **Canvas Rail** | `canvas.rail` | `#F1F0EA` | `rgb(241, 240, 234)` | Secondary navigation rail, map header chrome, intelligence sidebar |
| **Primary Ink** | `ink.primary` | `#141715` | `rgb(20, 23, 21)` | Headings, primary data readings, body copy (~17.5:1) |
| **Secondary Ink** | `ink.secondary` | `#4A524C` | `rgb(74, 82, 76)` | Supporting prose, helper text (~7.7:1) |
| **Muted Ink** | `ink.muted` | `#646D66` | `rgb(100, 109, 102)` | Timestamps, elevation metadata, table headers (~5.1:1) |

### Restrained Operational Signal Palette (Zero Decorative Purple/Gradients)
- **Critical / Closed:** `#B42318` on `#FEF3F2` (border `#FECDCA`)
- **Warning / Estimated / Restricted:** `#9A3412` on `#FFF7ED` (border `#FED7AA`)
- **Live Telemetry / Freeze Risk:** `#075985` on `#F0F9FF` (border `#BAE6FD`)
- **Verified / Open / Online:** `#166534` on `#F0FDF4` (border `#BBF7D0`)
- **Synthetic Simulation (Non-Operational):** `#334155` on `#F1F5F9` with **dashed** `#CBD5E1` / `#94A3B8` border (`is_simulated=true`)

---

## 2. Editorial Typography & Data Precision

- **Display Serif (`font-serif`):** `Newsreader` (optical size) for hero headlines, Citizen Safety banner, and section titles (`Winter Digital Twin`, `FROSTLINE AI Intelligence`, `Survival Resources & Vulnerability Priority`).
- **UI Sans (`font-sans`):** `Plus Jakarta Sans` with native Devanagari (`Noto Sans Devanagari`) and Bengali (`Noto Sans Bengali`) fallbacks.
- **Data Mono (`font-mono` + `.tabular-nums`):** `JetBrains Mono` with `font-variant-numeric: tabular-nums` enforced on all coordinates, elevations, isolation scores (`0–100`), supply runways (`days`), temperatures, and SHA-256 audit hashes.

---

## 3. Reusable Design Primitives (`apps/web/src/components/ui/Primitives.tsx`)

- **`TopographicBackdrop`**: Lightweight inline SVG Survey-of-India inspired contour lines in Sepal Green L447 (`#82856C`, 14% opacity) behind landing, citizen hero, and Digital Twin headers.
- **`PrimaryButton` / `SecondaryButton`**: Tactile `.btn-press` (`140ms cubic-bezier(0.23, 1, 0.32, 1)`, `:active scale(0.97)`), `min-h-[46px]`/`44px` touch targets, crisp focus outlines, `prefers-reduced-motion` compliant.
- **`DepletionBar`**: 14-day survival supply runway indicator across Food, Drinking Water (with `Freeze Risk` tag), Heating Fuel, and Essential Medicine, showing honest `"No stock data"` when inventory has not been recorded.
- **`EmptyInstrumentState` & `SkeletonBlock`**: Dashed Sepal-rule empty guidance cards and restrained CSS shimmer skeletons.

---

## 4. Three Coherent Role-Adaptive Experiences

1. **Citizens (`CitizenWorkspace.tsx`)**: Zero technical jargon. Immediately answers *"What is happening near me? Is my village at risk? What should I do? How can I request help?"* with two 52px primary actions (`Request Emergency Help`, `Report Road or Shortage`), plain-language warnings, IndexedDB offline outbox strip, and English / Hindi (`हिन्दी`) / Bengali (`বাংলা`) support.
2. **Field Responders (`ResponderWorkspace.tsx`)**: Outdoor gloved-hand console with 48px pass status controls (`Open` / `Restricted` / `Closed`), assigned field task Acknowledge/Verify buttons, unverified citizen report verification queue, and quick village stock logging.
3. **Command Centre (`CommanderOverview.tsx` + `HimalayanMap.tsx`)**: Asymmetric **8/4 layout** replacing generic KPI card grids — compact telemetry ribbon (calm neutral ink on zero counts), visually dominant Leaflet corridor map with custom SVG circular settlement risk beacons & rotated diamond mountain pass symbols + auto-fit viewport bounds, clickable settlement survival dossier (`DepletionBar` grid), right-hand Operational Intelligence Rail (Critical Alerts, Settlement Isolation rankings, chronological Operational Timeline), plus dedicated Operations, Resources, dashed-border **Winter Digital Twin**, and **FROSTLINE AI** workspaces.
