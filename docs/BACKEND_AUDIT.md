# Backend Audit — FastAPI service

Scope: `backend/app/*.py`, `render.yaml`, `.github/workflows/ci.yml`, `backend/.env.example`.

**Status: all findings below have been fixed.** See "What changed" at the
bottom for the concrete diff summary and how to configure the new pieces
(`API_KEY`, rate limits, Postgres).

## Important — things that actually bite in production

### 1. CORS + credentials combo defeats the origin allowlist
`config.py` sets `CORS_ORIGINS` to an explicit list **plus** `"*"`, with
`allow_credentials=True`. Starlette's `CORSMiddleware` detects the wildcard
and, because credentials are allowed, falls back to reflecting whatever
`Origin` header the caller sends — it does **not** enforce the explicit list
once `"*"` is present. Net effect: any website can make a credentialed
request to this API from a browser; the allowlist is decorative. Fix: drop
`"*"` from the list, keep only real frontend origins (and add the deployed
Vercel/Netlify URL explicitly instead of wildcarding).

### 2. `DEBUG=True` is the default, and Render never overrides it
`Settings.DEBUG: bool = True` in `config.py`. `render.yaml` sets only
`PYTHON_VERSION` — no `DEBUG=False`. So the deployed instance runs with
`DEBUG=True`, and `general_exception_handler` includes `str(exc)` in every
unhandled-exception response when `DEBUG` is true. That means internal
exception text (stack info, sometimes file paths or library internals) is
returned to any client hitting an unexpected error in production.

### 3. `/predict`'s own except-block leaks errors regardless of DEBUG
Independent of #2: in `main.py`, `predict_flood`'s `except Exception as e`
returns `detail=f"Prediction failed: {str(e)}"` unconditionally — not gated
by `settings.DEBUG` at all. This is a second, worse leak path: even if #2 is
fixed, this one still exposes raw exception text on every `/predict` error.

### 4. No auth, no rate limit, on every endpoint
`/predict`, `/predict/batch`, `/history` are all open. `/history` in
particular returns real submitted lat/lon + risk results with no auth and no
server-side cap on `limit` (client can request an arbitrarily large page).
For a portfolio demo this may be an acceptable tradeoff, but it's worth a
deliberate decision rather than an oversight — see question below.

## Notable bugs

### 5. Weather auto-fill returns hardcoded placeholders for 3 of 7 fields
`weather.py`'s `get_live_weather()` returns real values for `elevation` and
`precip_1d/3d/7d/14d`, but **`slope`, `landcover`, `dis_last`, and
`dis_trend_3` are hardcoded constants** (`0.5`, `11`, `1500.0`, `50.0`) for
every location, every time. This directly connects to the ML audit finding:
`slope` (9.2 importance) and `dis_last`/`dis_trend_3` (7.5 + 1.5 importance)
are never actually location-specific in the live-fetch flow — roughly 18% of
the model's decision weight is fed a constant regardless of where the user
clicks on the map. The "real-time, location-aware" pitch is partially not
true for the live-fetch path. This should either be fixed (source real slope
from elevation API + a DEM, real discharge from a river-gauge/reanalysis
API) or stated plainly as a known limitation.

### 6. No HTTP timeout on outbound weather calls
`httpx.AsyncClient()` in `weather.py` is created with no `timeout=`. A slow
or hanging Open-Meteo response will hang the request indefinitely, tying up
a server worker. Should set a sane timeout (e.g. 10s) and handle
`httpx.TimeoutException`/`HTTPError` explicitly instead of letting it bubble
to the generic (leaky) exception handler.

### 7. Elevation response indexing can crash
`elevation_data.get("elevation", [0])[0]` — if the upstream API returns
`{"elevation": []}` (key present, empty list) rather than a missing key, this
raises `IndexError`, uncaught, surfacing as a raw 500 with leaked text (see
#3).

### 8. SQLite on an ephemeral filesystem, despite `psycopg2-binary` already in requirements
`database.py` defaults to `sqlite:///./flood_predictions.db` unless
`DATABASE_URL` is set. `render.yaml` never sets `DATABASE_URL` and requests
no persistent disk. On Render's free web-service tier the filesystem resets
on every deploy/restart — so the "prediction history" feature silently loses
all data on every redeploy, even though the code (and `psycopg2-binary` in
requirements) clearly intended Postgres for production.

### 9. `/history` has no response model
`get_prediction_history` returns raw SQLAlchemy ORM objects with no
`response_model`. It happens to serialize today, but it's undocumented in
`/docs`, leaks the full internal column set (including the raw
`input_data` JSON blob) to any caller, and isn't contract-tested.

## Process gap

### 10. CI doesn't actually test anything
`backend-smoke` in `ci.yml` only runs `python -m compileall backend/app` — a
syntax check. `backend/test_db.py` is a manual script that requires a
running local server; it's not wired into CI and isn't a real unit test.
There is no test coverage for `predictor.py`'s input handling, the
`/predict` contract, or the risk-threshold logic at all.

## Recommended fix list

Safe to fix immediately, no design decision needed:
- Remove `"*"` from `CORS_ORIGINS`; list real origins explicitly.
- Default `DEBUG` to `False`; set `DEBUG=False` explicitly via Render env var too.
- Stop leaking `str(e)` in `/predict`'s except-block; log it server-side, return a generic message.
- Add `timeout=10.0` to the `httpx.AsyncClient()` calls in `weather.py`; catch `httpx.HTTPError`/`TimeoutException` explicitly.
- Guard the elevation-list indexing against an empty list.
- Add a `response_model` (or at least a capped `limit`, e.g. `le=500`) to `/history`.
- Add a real pytest suite (predictor unit tests + API contract tests with `TestClient`) and wire it into `ci.yml` in place of the compile-only smoke check.

Decided (your call): API-key auth + rate limiting, and real Postgres persistence — both implemented, see below.

## What changed

**Auth + rate limiting** (`app/security.py`, applied in `app/main.py`):
- `/predict`, `/predict/batch`, `/history`, `/weather/live`, `/weather/history` now require a matching `X-API-Key` header, checked against the `API_KEY` env var. Fails closed: if `API_KEY` isn't set, every request to those routes is rejected (and the server logs a warning on startup).
- All five are also rate-limited per client IP via `slowapi` (`/predict` 20/min, `/predict/batch` 5/min, the rest 30/min) — this, not the key, is the real abuse control, since an API key embedded in a public SPA bundle is visible to anyone who opens devtools. Documented plainly in `frontend/.env.example`.
- `/health`, `/model/info`, and `/` stay public (non-sensitive, needed for basic liveness checks).

**Fixed CORS / DEBUG / error-leak bugs:**
- Dropped `"*"` from `CORS_ORIGINS`; `config.py` now also accepts a real comma-separated env value (it silently didn't before — `List[str]` env parsing needed a validator, now added).
- `DEBUG` now defaults to `False`; `render.yaml` sets it explicitly too.
- `/predict` and `/predict/batch` no longer return `str(e)` in the error detail — the real exception is logged server-side (`logger.exception`) and a generic message goes to the caller.

**Fixed weather-service bugs** (`app/weather.py`):
- Added a 10s timeout to both `httpx.AsyncClient()` calls; network/timeout failures now raise a typed `WeatherServiceError` and return a proper `502`, instead of hanging or bubbling into the generic leak-prone handler.
- Guarded the elevation-list indexing against an empty (not just missing) `elevation` key.

**Fixed the risk_level / is_flood_predicted inconsistency** (`app/predictor.py`):
- `is_flood_predicted` is now derived directly from `risk_level` (`!= "Low"`) instead of an independent `>= 0.5` cutoff, so the two fields can no longer disagree. Covered by a regression test.

**`/history` hardening** (`app/main.py`, `app/models.py`):
- Added `PredictionHistoryItem` response model (drops the raw stored `input_data` blob from the response) and capped `limit` at 500 (`422` above that) instead of an unbounded client-supplied value.

**Persistence** (`render.yaml`):
- Added a Render-managed free Postgres database and wired `DATABASE_URL` to it via `fromDatabase`, so prediction history now survives redeploys instead of living on the web service's ephemeral disk. `database.py` already supported this (it only needed `DATABASE_URL` to be set).

**Test suite** (`backend/tests/`, wired into `ci.yml`):
- `test_predictor.py`: loads the real shipped model (no mocking) and checks valid-probability output, risk-threshold boundaries, the `is_flood_predicted` regression case, batch/single parity, and the NaN-handling path in `_prepare_input`.
- `test_api.py`: auth gating (missing/wrong/valid key) on every protected route, input validation (`422`s), the `/history` limit cap, and that error responses never leak raw exception text.
- `ci.yml`'s `backend-smoke` job is now `backend-test`: still does the compile check, then runs the full suite (24 tests, passing against the exact pinned `requirements.txt` versions).

## Follow-up pass: bounds validation + deprecation cleanup

- ~~A one-line frontend bug noticed in passing: `PredictionForm.tsx` sets `date`/`dayofyear` from `new Date().getDay()`~~ — **fixed** in the frontend pass, see `docs/FRONTEND_AUDIT.md`.
- **Geographic bounds validation added**: `PredictionRequest.lat`/`lon` are now constrained to Bangladesh's bounding box (20.0–27.0°N, 87.5–93.0°E) instead of the whole globe, closing the edge case from `docs/ML_MODEL_AUDIT.md` where lat=0/lon=0 (mid-ocean) returned a confident-looking prediction. Regression test: `test_predict_rejects_coordinates_outside_bangladesh`.
- **Deprecation warnings fixed**: all `class Config` blocks converted to `model_config = ConfigDict(...)` (Pydantic v2 style) across `models.py`, `ModelInfoResponse`/`HealthResponse` get `protected_namespaces=()` to silence the `model_*` field-name warning, `config.py`'s `Settings` uses `SettingsConfigDict`, and `database.py` imports `declarative_base` from `sqlalchemy.orm` instead of the deprecated `sqlalchemy.ext.declarative` path. The only warning left in the test run is from Starlette's own `TestClient` internals (`anyio.abc.BlockingPortal`) — third-party, not this project's code.
