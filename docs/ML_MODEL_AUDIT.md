# ML Model Audit — Shipped CatBoost Flood Classifier

**Scope:** black-box audit of `backend/models/catboost_multi.cbm` as currently deployed.
No training data or training code was used or is required — the original
CatBoost training notebook/dataset no longer exist (see project history).
This is the first real evaluation this model has had since it was built.

Reproduce with: `cd backend && python -m audit.audit_catboost`

## Headline finding: the model barely uses the weather data the app is built around

Global feature importance (CatBoost `PredictionValuesChange`):

| Feature | Importance | Share |
|---|---|---|
| lon | 17.3 | |
| elevation | 17.2 | |
| lat | 16.2 | |
| dayofyear | 10.3 | |
| slope | 9.2 | |
| dis_last | 7.5 | |
| landcover | 6.2 | |
| precip_14d | 3.3 | |
| date | 3.2 | |
| precip_7d | 2.7 | |
| precip_3d | 2.7 | |
| precip_1d | 2.6 | |
| dis_trend_3 | 1.5 | |

`lat`, `lon`, and `elevation` alone account for roughly half the model's decision
weight. All four precipitation features combined (`precip_1d/3d/7d/14d`) — the
entire point of the app's "fetch live weather" button and the 30-day history
chart — account for about 11%, less than `dayofyear` alone.

**Why this matters for the product story:** the UI's core workflow (pick a
location → fetch live weather → see precipitation trends → predict) implies
the forecast is driven by current conditions. In practice the model is
leaning mostly on *where* you are and *what time of year* it is, with rainfall
acting as a minor adjustment. That's not necessarily wrong (geography and
season are real flood drivers in Bangladesh), but it's a materially different
story than what the UI promises, and it should be stated plainly rather than
discovered by a reviewer.

## Monotonicity sweeps: several features move the wrong way

Held all other inputs at the sample in `test_data.json` and swept one feature
at a time across a realistic range.

- `precip_14d`: 0mm → 49.9% flood probability, 1200mm → 25.0%. **Probability
  goes DOWN as 14-day rainfall goes up.**
- `precip_1d/3d/7d`, `dis_last`, `dis_trend_3`: non-monotonic — probability
  bounces rather than tracking the input in one direction.
- `elevation`: mostly sensible (low elevation → higher risk) but not strictly
  monotonic either.
- `slope`: **completely flat** across 0–30° at this input point — zero local
  sensitivity despite a non-trivial (9.2) global importance score. Likely a
  tree-split/quantization artifact from the (lost) training distribution
  rather than a real relationship.

This pattern — strong global importance on geography/season, weak and
inconsistent sensitivity to rainfall/discharge — is consistent with the model
having partly learned "which places/seasons flooded historically" rather than
"how today's rain translates into today's risk." Without the original
training data this can't be proven, but it's the most likely explanation and
should be written up as a known limitation, not silently shipped.

## Edge cases

- ~~No input validation: lat=0, lat=90, lon=-180 (none inside Bangladesh, one
  literally mid-ocean) all return a confident-looking probability instead of
  an error.~~ **Fixed**: `PredictionRequest.lat`/`lon` are now constrained to
  Bangladesh's bounding box (20.0-27.0°N, 87.5-93.0°E) in `models.py`, so
  these now return `422` instead of a prediction. See
  `test_predict_rejects_coordinates_outside_bangladesh` in `test_api.py`.
- `NaN` input silently becomes `0.0` via `fillna(0.0)` in `predictor.py`. If
  the live weather API fails and returns a missing precipitation value, the
  app will silently substitute 0 and still return a normal-looking
  prediction — the user has no way to know the input was incomplete. Given
  that `precip_14d=0` is this model's *highest*-risk point in the sweep above,
  a weather-API hiccup could quietly produce an elevated-risk reading instead
  of an error.
- All-zero input returns a low, internally-consistent probability (0.005) —
  no crash, which is good.

## A real (non-data) consistency bug

`risk_level` uses thresholds 0.3 / 0.6 (`config.py`), but `is_flood_predicted`
uses a hardcoded, separate cutoff of 0.5 (`predictor.py`). 0.5 sits *inside*
the "Medium" band (0.3–0.6), so a prediction can come back as
`risk_level: "Medium", is_flood_predicted: true` for one location and
`risk_level: "Medium", is_flood_predicted: false` for another, with no way
for a user to tell why. This is independent of any data/training issue and
should just be fixed — either derive `is_flood_predicted` from the same
thresholds, or document why two separate cutoffs exist.

Also: the 0.3/0.6 thresholds themselves have no documented justification
anywhere in the repo (no ROC/PR curve, no stated target precision/recall).

## Real-world validation: a genuine accuracy measurement

The findings above are behavioral (sensitivity/consistency), not an accuracy
number — there's no labeled test set from the original (lost) training
pipeline. To get an actual measurement, a **new, independent validation set**
was built from scratch using real documented flood events, since none of the
original training data survives.

**Method** (`backend/audit/build_real_validation_set.py` →
`backend/audit/evaluate_real_events.py`):

- **18 positive (flood) samples**: specific district/date pairs drawn from
  documented Bangladesh flood events — Dartmouth Flood Observatory Event 4466
  (NE Bangladesh, Mar–Apr 2017), the Jul 2020 floods (ReliefWeb
  FL-2020-000161-BGD), the May–Jun 2022 Sylhet–Sunamganj flash flood, the
  May 2024 floods/Cyclone Remal coastal flooding (UN Bangladesh), and the Aug
  2024 eastern Bangladesh floods (NASA Applied Sciences). Full source per
  row is in `real_events_dataset.json`.
- **16 negative (non-flood) samples**: the same and other districts during
  clear dry-season dates (mid-January) or in historically low-flood-risk
  northwestern districts (Rajshahi, Rangpur, Panchagarh, Dinajpur) during
  monsoon season.
- **Features actually fetched live, not guessed**, from free/keyless APIs:
  - `precip_1d/3d/7d/14d` — Open-Meteo Historical Weather API (ERA5
    reanalysis, archive-api.open-meteo.com), real daily precipitation ending
    on the event date.
  - `dis_last`, `dis_trend_3` — Open-Meteo Flood API (GloFAS river discharge,
    flood-api.open-meteo.com), real values for the event date and 3 days
    prior.
  - `elevation` and `slope` — Open-Meteo Elevation API, with slope computed
    as a finite-difference gradient from 4 points ~1.1km around the center
    (coarser than a true high-res DEM slope, but real computed terrain, not
    a constant).
  - `landcover` — **not available from any free API without downloading and
    processing full-resolution raster tiles** (e.g. ESA WorldCover), which
    is out of scope here. Every row uses the same placeholder value (`11`)
    already used elsewhere in this project. This is a known, stated gap in
    this validation, not a silent one.
  - `dayofyear`/`date` — computed directly from each event's real calendar date.

**Results** (34 events, 18 flood / 16 non-flood; full per-event table in
`backend/audit/real_events_results.csv`):

| Metric | Value |
|---|---|
| Accuracy | 0.353 |
| Precision | 0.250 |
| Recall | 0.111 |
| F1 | 0.154 |
| **ROC-AUC** | **0.250** |

A ROC-AUC of 0.25 is *worse than a coin flip* (0.5 = random, 1.0 = perfect).
The model's mean predicted probability was **lower for actual flood events
(0.095) than for non-flood events (0.289)** — on this set, it is
systematically more confident about floods that didn't happen than ones that
did. It caught only 2 of 18 real documented floods (11% recall), and a naive
"always predict no flood" baseline would have scored 47% accuracy — higher
than the model's 35%.

**A concrete, illustrative example** of why: four zero-rainfall,
dry-season January samples (`Jamalpur_dry_2019`, `Netrokona_dry_2019`,
`Sylhet_dry_2019`, `Sunamganj_dry_2019` — all `precip_1d/3d/7d/14d = 0`)
scored 0.89, 0.94, 0.53, and 0.54 respectively — two of them landing in
"High" risk with zero rainfall at any lag. The only real differences between
these rows are static geography (elevation 11–26m, slope 0.06–0.18°) and
discharge. This is the feature-importance finding from the black-box audit,
now directly confirmed on real data: the model is substantially a low-elevation
lookup table, not a rainfall-responsive classifier.

**Caveats on this validation itself** (stated plainly, not hidden):

- Small sample (n=34). Confidence intervals on these metrics are wide — but
  an AUC this far below 0.5, and this consistent with the independently-derived
  black-box findings (inverse `precip_14d` relationship, geography dominance),
  is unlikely to be pure noise.
- Events were hand-selected from public reporting, not randomly sampled —
  but these are large, well-documented, unambiguous floods, which if
  anything should be *easier* for a working model to catch, not harder.
- One fixed lat/lon per district (district HQ town), vs. flooding that is
  often sub-district/river-reach specific — possible spatial mismatch
  between the label and the exact queried point.
- `landcover` fixed at a placeholder for every row (see above) — adds noise,
  doesn't explain the direction of the result (the model still scores real
  rainfall events lower than zero-rainfall events).
- Discharge comes from GloFAS's nearest 5km grid cell, which may not sit on
  the exact flooded river reach.

None of these caveats plausibly flip the headline result — they'd add noise
around it, not reverse it into "the model actually works."

## What this does NOT tell us

The original behavioral audit (feature importance, monotonicity) is about
*why* the model behaves as it does; this section's validation is about
*whether its predictions match reality*. Together they tell a consistent
story, but this is still a 34-event, partly-approximated validation set, not
a rigorous held-out test split from the original training distribution
(which no longer exists). Treat the exact numbers as indicative, not
precise — the direction and size of the gap (worse than random, worse than
the naive baseline) is the load-bearing finding, not the third decimal place.

## Recommended next steps

1. ~~Fix the threshold inconsistency (`risk_level` vs `is_flood_predicted`)~~ — **done**, see `docs/BACKEND_AUDIT.md`.
2. ~~Add geographic bounds validation and surface upstream-data failures instead of silently defaulting to 0~~ — **done**, see `docs/BACKEND_AUDIT.md`.
3. **State this real-world validation result plainly wherever the project is presented** (README, resume talking points, interview answers) — "I built a model, audited it, and measured that it performs worse than random on real historical events, here's exactly why and what I'd do differently" is a materially stronger story for an ML role than a silently-shipped model with no evaluation at all.
4. If this project is revisited for a real rebuild: the fix is not more tuning of the current model — it's retraining with the geography features downweighted/removed or interacted properly with the temporal/weather features, on a larger and more rigorously sampled real-event dataset than the 34 used here, ideally with real (not placeholder) land cover.
