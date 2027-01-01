# Frontend Audit — React + TypeScript SPA

Scope: `frontend/src/**`. `npm run build` (`tsc && vite build`) currently
**passes with zero TypeScript errors** — strict mode, `noUnusedLocals`, and
`noUnusedParameters` are all already on in `tsconfig.json`, which is good
hygiene. The issues below are behavioral/architectural, not compile errors.

**Status: all findings below have been fixed.** See "What changed" at the
bottom. `npm run build` passes after every change described here.

## Bugs

### 1. `dayofyear` is computed as day-of-*week*, duplicated in two places
`PredictionForm.tsx` and `ComparisonTool.tsx` both do:
```ts
date: new Date().getDay(),       // returns 0-6 (Sun-Sat)
dayofyear: new Date().getDay(),  // same bug, same line pattern
```
`getDay()` is day-of-week, not day-of-year. Every prediction made without
manually picking a historical date (via `HistoricalChart`'s date picker,
which *does* compute real day-of-year correctly) sends a near-meaningless
value (0–6) into a feature the ML audit found has real importance (~10%,
more than all four precipitation features individually). This was flagged
during the backend pass too — it's frontend code, fixed here.

### 2. No debounce on lat/lon → a fetch per keystroke, now rate-limited
`PredictionForm` renders `<HistoricalChart lat={formData.lat} lon={formData.lon} .../>`
directly off live form state. `HistoricalChart`'s `useEffect` depends on
`[lat, lon]`, so typing "23.8103" into the latitude field character-by-character
fires a new `/weather/history` request on every keystroke. This was always
wasteful; now that the backend rate-limits that endpoint to 30/min (see
`docs/BACKEND_AUDIT.md`), a user manually typing coordinates can realistically
trip their own rate limit and see the chart fail with a 429.

### 3. Three different, inconsistent ways of calling the backend
- `services/api.ts` uses `fetch`, has `API_BASE_URL`/`API_KEY` constants, and exports `predictFlood`/`getModelInfo`/`checkHealth`.
- `PredictionForm.tsx` and `HistoricalChart.tsx` each independently read `import.meta.env.VITE_API_URL`/`VITE_API_KEY` and call `axios.get(...)` directly, duplicating the base-URL/key logic outside `api.ts`.
- `ComparisonTool.tsx` correctly uses `predictFlood` from `api.ts`.

Net effect: the same config/header logic is duplicated three times, and a
future change (e.g. rotating the API key header name) means hunting down
three call sites instead of one module.

### 4. API error handling silently loses validation error details
`api.ts`'s `handleResponse` does `error.message || 'HTTP ${status}'`. FastAPI's
own 422 validation-error responses have the shape `{"detail": [{"loc": [...],
"msg": "...", "type": "..."}]}` — no top-level `message` field. So when a user
submits, say, an out-of-range latitude, the UI shows a generic "HTTP 422"
instead of the actual validation message, even though the backend sent a
perfectly good explanation.

## Dead / unreachable code

### 5. `SavedLocations.tsx` is never rendered anywhere
It's a complete, working component (list, load, delete) but no route or
parent component ever imports `<SavedLocations />`. Worse, nothing in the
app ever writes to the `saved-locations` localStorage key it reads from —
there's no "Save this location" button anywhere in `PredictionForm` or
elsewhere. Even if it were wired in, it would permanently show "No saved
locations yet." This is a half-built feature, not a bug — needs a product
decision (finish it or remove it), not just a fix.

### 6. `Header.tsx` is unused
Superseded by `Navigation.tsx` (which has its own logo/branding) but never
deleted. Confirmed zero references anywhere in `src/`.

## Design/consistency issues

### 7. `RiskGauge` hardcodes its own copy of the risk thresholds
```ts
if (probability < 0.3) return 'var(--risk-low)';
if (probability < 0.6) return 'var(--risk-medium)';
```
These happen to match `backend/app/config.py`'s `LOW_RISK_THRESHOLD`/
`MEDIUM_RISK_THRESHOLD` today, but nothing keeps them in sync — the
component already receives a `riskLevel` prop (computed correctly by the
backend) and simply doesn't use it, recomputing its own answer instead. If
the backend thresholds ever change, the gauge color and the risk badge text
next to it can disagree.

### 8. Marker icons loaded from a CDN pinned to an older Leaflet version
`MapSelector.tsx` pulls marker icon images from
`cdnjs.cloudflare.com/.../leaflet/1.7.1/...` while `package.json` installs
`leaflet@^1.9.4`. Works today, but it's an unpinned external dependency with
a version mismatch, and the map silently breaks offline or if that CDN path
changes.

### 9. Unsplit bundle: 1.2MB main chunk (378KB gzipped)
`npm run build` warns about chunks over 500KB. `jsPDF` (and its `html2canvas`
dependency, visible in the build output) is imported at the top of
`ExportPDF.tsx`, which is always mounted as part of `ResultCard` — so every
visitor downloads the PDF-export library on page load, whether or not they
ever click "Export PDF Report."

### 10. Native `alert()` / `confirm()`-style UX for errors
`PredictionForm.fetchLiveData` and `ComparisonTool.addLocation` both use the
browser's native `alert()` for error/limit messages, inconsistent with the
rest of the app's styled `.error-card`/glass-panel error presentation
(visible in `App.tsx`'s `PredictionPage`).

### 11. No retention cap on localStorage growth
`prediction-history` (`App.tsx`) and `flood-alerts` (`App.tsx`,
`AlertCenter.tsx`) both grow without bound on every prediction — never
trimmed. Low severity (would take a very long time to matter), but easy to
cap while touched.

### 12. Client-side inputs don't mirror backend validation ranges
Every numeric input in `PredictionForm`/`ComparisonTool` is a bare
`type="number"` with no `min`/`max` — a user can type `lat: 500` and only
find out it's invalid after a round trip to the backend (and, per #4, without
even seeing why).

### 13. `ComparisonTool` varies only lat/lon/precipitation; everything else is a fixed constant per location
Every compared location gets identical `elevation: 10, slope: 0.5,
landcover: 11, dis_last: 1500, dis_trend_3: 100` regardless of where it is.
Per the ML audit, `elevation` alone carries more feature importance than all
four precipitation fields combined — so the one tool explicitly built to
"compare flood risk across locations" pins the single most influential
varying-by-location feature to a constant. Same root cause as the backend's
weather-autofill placeholders (`docs/BACKEND_AUDIT.md` #5): the product
doesn't have a source of real per-location elevation/slope/discharge wired
into every flow that needs it yet.

## Recommended fix list

Safe to fix immediately, no design decision needed:
- Fix `dayofyear`/`date` in both `PredictionForm` and `ComparisonTool` to compute real day-of-year.
- Debounce the lat/lon values passed into `HistoricalChart` (or debounce the fetch itself).
- Centralize all backend calls into `services/api.ts`; remove the duplicated axios/env-var logic from `PredictionForm` and `HistoricalChart`.
- Parse FastAPI's actual validation-error shape in `handleResponse` so real messages reach the UI.
- Delete `Header.tsx` (confirmed unused).
- Make `RiskGauge` use its existing `riskLevel` prop instead of recomputing thresholds.
- Fix the Leaflet marker-icon CDN version to match the installed package version.
- Lazy-load `ExportPDF`/`jsPDF` via dynamic `import()` so it's not in the initial bundle.
- Replace the two `alert()` calls with the app's existing styled error pattern.
- Cap `prediction-history` and `flood-alerts` length on write (e.g., keep the most recent 200).
- Add `min`/`max` to numeric inputs matching the backend's Pydantic constraints.

Decided (your call): finish `SavedLocations`, and extend `ComparisonTool` with real per-location terrain/discharge fields — both implemented, see below.

## What changed

**Bug fixes:**
- Added `src/utils/date.ts` (`getDayOfYear`) and replaced every `new Date().getDay()` flood-risk-input use in `PredictionForm.tsx` and `ComparisonTool.tsx` with it. `HistoricalChart`'s date-picker path already computed this correctly and is unchanged.
- Added `src/hooks/useDebouncedValue.ts`; `HistoricalChart` now debounces the `lat`/`lon` it receives by 600ms before fetching, so typing coordinates no longer fires a request per keystroke.
- `services/api.ts`'s `handleResponse` now parses FastAPI's actual error shapes: the `{"detail": [{loc, msg, type}]}` validation-error array (joined into a readable message), the backend's own `{error, message, detail}` HTTPException wrapper, and falls back to raw response text for non-JSON bodies (e.g. the rate limiter's plain-text 429).

**Centralized API calls** (`services/api.ts`):
- Added `getLiveWeather`/`getHistoricalWeather`, both sending the `X-API-Key` header via a shared `authHeaders()` helper.
- `PredictionForm.tsx` and `HistoricalChart.tsx` no longer call `axios` directly or duplicate `VITE_API_URL`/`VITE_API_KEY` reads — both now go through `services/api.ts`, which is the only place that logic lives.
- Removed the now-fully-unused `axios` dependency from `package.json` and `vite.config.ts`'s `optimizeDeps`.

**Dead code:**
- Deleted `Header.tsx`/`Header.css` (confirmed zero references; superseded by `Navigation.tsx`).

**Consistency fixes:**
- `RiskGauge` now colors itself from the `riskLevel` prop it already received, instead of a second hardcoded copy of the 0.3/0.6 thresholds.
- Fixed the Leaflet marker-icon CDN URLs to `1.9.4`, matching the installed `leaflet` package version instead of an arbitrary older one.
- Replaced both native `alert()` calls (`PredictionForm`'s weather-fetch failure, `ComparisonTool`'s 3-location limit) with inline styled messages consistent with the rest of the app.
- Capped `prediction-history` (200 entries) and `flood-alerts` (200 entries) in `App.tsx` so they don't grow unbounded in localStorage forever.
- Added `min`/`max` to numeric inputs in `PredictionForm` and `ComparisonTool` matching the backend's Pydantic constraints (lat -90..90, lon -180..180, precipitation/discharge/slope >= 0), so the browser's native validation catches obviously-invalid values before a round trip.

**Bundle size:**
- `ExportPDF` (and its `jsPDF`/`html2canvas` dependency chain) is now lazy-loaded via `React.lazy`/`Suspense` in `ResultCard.tsx` instead of bundled into the initial load. Measured effect: main chunk gzip size dropped from 378KB to 239KB; `ExportPDF` now ships as its own 125KB-gzip chunk, loaded only once a prediction result exists. The build still warns about chunk size overall (leaflet/recharts/router remain in the main chunk) — further route-level code-splitting (lazy-loading the Dashboard/Analytics pages) would cut it further but wasn't done here, to keep this pass scoped to the audit's findings.

**Finished `SavedLocations`:**
- `PredictionForm` now has a "Save Location" row (optional nickname + button) that appends the current lat/lon to the `saved-locations` localStorage list, and renders `<SavedLocations onLoadLocation={...} />` beneath it so saved locations can be loaded back into the form. A `locationsVersion` counter forces the list to re-read localStorage after a save (simplest option; no shared state store was introduced for this).

**Extended `ComparisonTool`:**
- `ComparisonLocation` (types/index.ts) gained optional `elevation`, `slope`, `landcover`, `dis_last`, `dis_trend_3` fields. The comparison card UI now has a "Terrain & River" input group for them (defaulted to the same sample values `PredictionForm` uses), and `runComparison` sends each location's own values instead of one hardcoded set for every card — so comparisons now actually vary the features the ML audit found matter most (elevation in particular), not just precipitation.

**Test suite** (`frontend/src/**/*.test.{ts,tsx}`, wired into `ci.yml`):
- Added Vitest + React Testing Library (`npm test` / `npm run test:watch`). 20 tests across 4 files:
  - `utils/date.test.ts` — `getDayOfYear` correctness (leap years, year boundaries), with an explicit regression guard against the original day-of-week bug.
  - `hooks/useDebouncedValue.test.ts` — confirms rapid changes (simulated fast typing) don't resolve until input settles, using fake timers.
  - `services/api.test.ts` — all four error-body shapes (success, FastAPI validation array, the backend's HTTPException wrapper, non-JSON rate-limiter text, empty body).
  - `components/RiskGauge.test.tsx` — regression test that color comes from the `riskLevel` prop, not a recomputed threshold.
- Writing the `api.test.ts` tests caught a real bug in the same pass: `handleResponse`'s original fallback logic called `response.json()` then, on failure, `response.text()` on the *same* `Response` object - a body can only be read once, so the fallback silently threw and was swallowed, meaning the plain-text rate-limiter message (and any other non-JSON error body) never actually reached the UI. Fixed by reading the body as text once and parsing that, rather than trying two separate body reads.
- `ci.yml`'s frontend job (renamed `frontend-build` → `frontend-test`) now runs `npm test` before `npm run build`.

**Further bundle-size reduction** (route/component-level code splitting):
- Checked the original assumption first: `Dashboard`/`Analytics` aren't the
  only place `recharts` is used - `HistoricalChart` on the home page
  (`PredictionForm`) renders it unconditionally, so naively lazy-loading only
  the `/dashboard` route wouldn't actually defer `recharts` out of the
  default page's load. Split both the routes *and* `HistoricalChart`/
  `MapSelector` as components:
  - `Dashboard`, `Analytics`, `SafetyTips` routes lazy-loaded via
    `React.lazy` in `App.tsx`, wrapped in one `<Suspense>` around `<Routes>`.
  - `MapSelector` (behind the "Show Map" toggle - most visits never open it)
    and `HistoricalChart` (always visible, but not needed for the form to
    become interactive) lazy-loaded as components in `PredictionForm`.
- **Result**: main chunk went from 786KB/239KB gzip to **254KB/81KB gzip**
  (~66% reduction in the critical-path bundle). `MapSelector`
  (leaflet, 154KB/45KB gzip) and the recharts chunk (344KB/103KB gzip,
  shared by `HistoricalChart` and `Dashboard`) now load asynchronously
  instead of blocking initial page load.

## Still open (not addressed here)

- Test coverage is intentionally narrow (pure logic + one regression-prone component), not exhaustive component/integration coverage of `PredictionForm`, `ComparisonTool`, etc. - those would need mocking `fetch`/leaflet more heavily for comparatively less payoff.
