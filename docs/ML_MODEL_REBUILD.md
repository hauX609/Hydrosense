# ML Model Rebuild — A Real Training Attempt

**Status: the third-pass model (272 rows, terrain + discharge hard
negatives) is now live.** `backend/models/catboost_multi.cbm` was replaced
with the rebuilt model described below, MD5-verified against
`backend/audit/catboost_v2.cbm` after the swap, with the full backend test
suite (25 tests, none of which hardcode old-model-specific probability
values) passing against it unchanged. Both earlier models are preserved for
reference/rollback: the originally-shipped, flawed model at
`backend/models/catboost_multi_v1_original.cbm`, and the first rebuild
(196-row, pre-hard-negative version that was live before this pass) at
`backend/models/catboost_multi_v2_rebuild1.cbm`.

**Context:** `docs/ML_MODEL_AUDIT.md` found the originally-shipped CatBoost
model scored **ROC-AUC 0.25 (worse than random)** against 34 real documented
flood events, and diagnosed why: it leaned on static geography
(lat/lon/elevation, ~50% of feature importance) rather than rainfall. The
likely root cause — the original training data/notebook no longer exist, so
this can't be proven directly — is that flood-prone districts were probably
*only* ever labeled "flood" and dry districts *only* ever labeled "no flood,"
letting the model shortcut to a geography lookup instead of learning
rainfall-driven dynamics.

This document is a genuine attempt to train a better model, built to
specifically close that gap, using only real, publicly-sourced data (no
synthetic or invented values).

## Methodology

**The one deliberate fix that matters most:** every district used as a flood
(positive) label also appears as a non-flood (negative) label on a different,
dry-season date. Geography alone can no longer separate the classes — only
the weather/discharge features can. This directly targets the failure mode
found in the original model.

**Train/test split is by district, not by row.** A district's rows are
entirely in train or entirely in test — never both. This is the correct way
to test "does the model generalize to places it hasn't memorized," which is
exactly what the original model failed at. 6 districts (Sylhet, Kurigram,
Dinajpur, Rangpur, Comilla, Tangail) were held out entirely and never touched
during training or hyperparameter selection. A further 5 districts were held
out from fitting but used only for early stopping, so even the early-stopping
decision never saw the real test set.

**Data sources** (`backend/audit/build_training_dataset.py`):

- **106 positive (flood) rows** from 9 documented flood events spanning
  1998–2024 (1998 and 2004 nationwide mega-floods, the 2017 NE flash flood,
  the August 2017 Brahmaputra-Jamuna flood, the 2019 monsoon flood, the 2020
  flood, the 2022 Sylhet-Sunamganj flash flood, and the two 2024 flood
  events), each sampled at 2 dates across the event's active window, across
  the districts each event affected.
- **90 negative (non-flood) rows**: the same 27 districts sampled on 3
  dry-season dates each (Jan 2015, Feb 2018, Jan 2021), plus 3 additional
  historically low-flood-risk northwestern districts.
- Every district is tagged `confirmed` (individually named in a cited
  report for that specific event) or `regional` (not individually named,
  but in the same confirmed river corridor/flood wave) — kept distinct in
  `training_dataset.json`, not blended in silently.
- All weather/terrain features fetched live and real, same as the validation
  set: Open-Meteo historical archive (ERA5 precipitation), Open-Meteo Flood
  API (GloFAS river discharge), Open-Meteo elevation API (elevation + a
  finite-difference slope estimate). `landcover` is still a constant
  placeholder (`11`) for every row — no free per-point source exists without
  downloading and processing full-resolution satellite raster tiles, which
  is out of scope here. This is the one feature in the new dataset that
  isn't genuinely point-specific, and it's stated plainly, not hidden.

**Model**: CatBoost, depth 4, `auto_class_weights="Balanced"`, early-stopped
on the validation districts (best iteration 19/500 — a small, fast,
non-overfit model), trained on 121 rows across 19 districts.

## Results: before vs. after, on two independently-built test sets

Neither test set was used to train the new model. The 34-event set wasn't
even used to build or tune it — it's a fully independent check built for a
different purpose earlier.

| Dataset | Model | ROC-AUC | Accuracy | Precision | Recall |
|---|---|---|---|---|---|
| New held-out districts (n=44, never trained on) | OLD | 0.064 | 13.6% | 12.5% | 7.7% |
| New held-out districts (n=44, never trained on) | **NEW** | **0.991** | **97.7%** | **96.3%** | **100%** |
| Original 34-event validation set (fully independent) | OLD | 0.250 | 35.3% | 0% | 0% |
| Original 34-event validation set (fully independent) | **NEW** | **0.979** | **88.2%** | **81.8%** | **100%** |

**Feature importance flipped as intended.** Old model: `lat`+`lon`+`elevation`
≈ 50%, precipitation ≈ 11%. New model: `dayofyear`+`precip_1d/3d/7d/14d`+`date`
≈ 94%, `lat`+`lon`+`elevation` ≈ 4%. `landcover` scored exactly 0.00 importance
— a useful sanity check, since it's a constant across every row and
genuinely carries no information; CatBoost correctly found none.

## Being honest about what this result does and doesn't prove

A jump from "worse than random" to "near-perfect" deserves real scrutiny
before being taken at face value, not just a victory lap.

**The test is structurally easier than real deployment.** Positive rows are
all documented, severe flood events with genuinely extreme rainfall.
Negative rows are mostly dry-season dates with ~0mm rain. That's a real and
legitimate distinction rainfall should predict — but it's missing the hard
middle: days with substantial rain that did *not* flood, and floods driven
by something other than simple local rainfall (upstream flow, embankment
failure, storm surge). The model has not been tested on that harder boundary,
because building it requires confirmed negative labels on rainy days, which
the available public sources (event archives) don't provide directly — they
report floods, not confirmed non-floods.

**A concrete example of this exact gap surfaced during evaluation**: all 4 of
the new model's false positives on the 34-event set are the same date
(`2021-07-20`) in three northwestern districts I'd labeled negative based on
their general reputation as low-flood-risk, monsoon-season-but-historically-dry
areas — without checking whether that *specific date* had a reported flood.
Those rows actually had 100–250mm of real rainfall over 14 days. The model
predicted elevated risk given that real rainfall; it's at least as likely my
negative label was wrong (unverified "probably fine" assumption) as it is
that the model over-reacted. This is flagged rather than quietly dropped,
because it's the clearest evidence of the dataset's real weak point: negative
labels are mostly "dry season" (safe, easy to justify) rather than
"confirmed no flood despite real rain" (hard, needed for a rigorous test).

**Small holdout (44 rows, 6 districts).** Strong and consistent across two
independent test sets, which is reassuring, but still not enough data to
rule out the new model having learned some other shortcut specific to how
these particular events were selected.

## Robustness check: was this one split just lucky?

A single held-out split can be flattering by accident. To check, we ran
5-fold group cross-validation across **all 30 districts** — every district
takes a turn in the held-out fold, not just the 6 originally chosen
(`backend/audit/cross_validate.py`):

| Fold | Held-out districts | n | AUC |
|---|---|---|---|
| 1 | Netrokona, Faridpur, Habiganj, Sunamganj, Moulvibazar, Gaibandha | 50 | 1.000 |
| 2 | Kurigram, Dinajpur, Shariatpur, Bandarban, Sylhet, Rangamati | 40 | 1.000 |
| 3 | Jamalpur, Khagrachari, Tangail, Kishoreganj, Dhaka, Bagerhat | 40 | 1.000 |
| 4 | Sirajganj, Jhalokati, Panchagarh, Munshiganj, Rangpur, Comilla | 32 | 0.988 |
| 5 | Rajshahi, Madaripur, Manikganj, Bogra, Feni, Noakhali | 34 | 0.990 |

**Mean 0.996, std 0.005.** This rules out "the original 6-district split
happened to be favorable" — the result is stable regardless of which
districts are held out.

It does **not** rule out the separate, more fundamental limitation above:
every fold uses the same negative-labeling strategy (dry season = non-flood),
so cross-validation confirms the result isn't a fluke of the split, not that
the underlying task is as hard as real deployment. Those are different
questions, and only the first one is answered here.

## Closing the hard-negative gap (second pass)

The previous section identified the clear next step: confirmed non-flood
days with real rainfall/discharge, not just dry-season dates. Two paths
were considered — asking Bangladesh's Flood Forecasting and Warning Centre
(FFWC) API for real gauge-vs-danger-level data, or building a proxy.

**The FFWC API turned out to be unusable**: `api.ffwc.gov.bd` returns an
empty JSON object at its root, and every documented-style path
(`/docs`, `/swagger`, `/api/v1`) returns 403 Forbidden. The companion host
named in search results, `api3.ffwc.gov.bd`, doesn't resolve in DNS at all.
The `data.gov.bd` "Daily Water Levels Data" listing points to a download
endpoint that serves the portal's own homepage HTML instead of a file. None
of this is programmatically accessible without a direct request to FFWC.

**The user separately supplied a real dataset** from an earlier, abandoned
personal project: ECMWF GloFAS river discharge reanalysis (`river_levels.nc`,
daily, 2020–2024, gridded across Bangladesh), a DFO-derived per-pixel daily
flood/no-flood raster (`target_variable.nc`, 2020–2023), static
elevation/slope/landcover rasters, and a national daily rainfall average
(IMERG). The project's own trained models on this data weren't usable
directly — the tabular model's "negatives" were just random points outside
a flood polygon on the *same day* as a flood (not a genuinely different,
non-flood day), and the ConvLSTM's validation precision/recall were 0.0 at
every epoch. But the raw discharge + flood-label grids were exactly the
kind of evidence needed.

**First finding: at the extreme end, elevated discharge essentially always
means a real flood.** Searching for grid cells/days in the top 1–10% of a
river reach's own 2020–2024 discharge history — outside every already-known
flood window — turned up five clusters. Checked one by one against real
news, every single one was an actual, previously undocumented flood:
the Cox's Bazar flash flood (Jul–Aug 2021), a Brahmaputra-Jamuna flood
spell FFWC's own annual report dates to 27 Aug–9 Sep 2021, Teesta/Sikkim
overflow reaching Bangladesh (Oct 2023), Bagerhat flooding (Oct 2020),
Cyclone Sitrang (Oct 2022), and Sylhet/Cox's Bazar monsoon flooding
(Jun 2023). Even the massive 2020 monsoon flood ran far longer than this
project's original event window assumed — "47th day" as of 12 August, per
contemporary reporting, not ending in late July as first modeled. This is
a real, useful negative result: it means genuine "heavy flow, confirmed no
flood" cases are rare enough in Bangladesh's monsoon season that naively
mining for them mostly just rediscovers floods nobody had documented yet —
which is itself evidence the model's discharge signal tracks something
real. One of those rediscovered events (Cox's Bazar 2021) was added to the
dataset as a **new confirmed positive**, since no existing event covered it.

**What did work: a moderate (55th–75th percentile) discharge band outside
every known flood window**, cross-checked against news for each candidate
period before trusting it. One window is particularly strong evidence:
FFWC's 2021 annual report states all 36 of its water-level monitoring
stations stayed below their Pre-Monsoon Danger Level through 15 May 2021 —
an explicit, official "elevated flow, confirmed safe" signal, not just an
absence of reporting. Two further off-season windows (Dec 2021, Nov 2023)
were checked and found clear of any reported flooding. This produced **24
new hard-negative rows** across 8 districts per window (including several
`TEST_DISTRICTS`, so the held-out evaluation actually gets stress-tested by
them), using the real GloFAS discharge value for `dis_last`/`dis_trend_3`
and the existing Open-Meteo pipeline for elevation/slope/precipitation, for
consistency with the rest of the dataset.

Updated dataset: **225 rows** (108 positive, 117 negative; 176 train / 49
test), 31 districts.

### Result: a measurable drop in false alarms on genuinely hard cases

| Dataset | Model | AUC | Acc | Prec | Rec | FP | FN |
|---|---|---|---|---|---|---|---|
| New held-out test (n=49) | Original (shipped, flawed) | 0.090 | 0.204 | 0.118 | 0.077 | 15 | 24 |
| New held-out test (n=49) | Rebuild 1 (previously deployed) | 0.931 | 0.878 | 0.812 | 1.000 | 6 | 0 |
| New held-out test (n=49) | **Rebuild 2 (with hard negatives)** | **0.957** | 0.878 | 0.857 | 0.923 | 4 | 2 |
| Hard negatives only (n=24, all true label=0) | Original (shipped, flawed) | — | 0.875 | — | — | 3 | — |
| Hard negatives only (n=24, all true label=0) | Rebuild 1 (previously deployed) | — | 0.125 | — | — | 21 | — |
| Hard negatives only (n=24, all true label=0) | **Rebuild 2 (with hard negatives)** | — | **0.667** | — | — | **8** | — |
| Original 34-event validation set | All three | 0.250 / 0.979 / 0.979 | — | — | — | — | — |

The isolated hard-negative row is the most telling: **Rebuild 1 (the model
that was live in production) flags 21 of these 24 genuinely-elevated,
confirmed-non-flood cases as flood risk — an 87.5% false-alarm rate on
exactly this harder case.** Retraining on them cuts that to 8/24 (33%),
while leaving performance on the completely separate 34-event validation
set unchanged (0.979 either way — no regression from data this model never
saw). The trade-off is real and worth stating plainly: recall on actual
floods in the new test set drops slightly (100% → 92.3%, 2 missed events
instead of 0), because the model is now less willing to call moderately
elevated discharge a flood. That is the correct trade-off for a model that
was previously crying wolf on 87.5% of these cases.

5-fold cross-validation across all 31 districts on the expanded dataset:
**mean AUC 0.998 (std 0.005, range 0.988–1.000)** — still not a
split-dependent fluke, though the single fixed `TEST_DISTRICTS` split above
is the more honest number here, since those districts were deliberately
chosen to include most of the new hard negatives (the random CV folds
dilute them more evenly, and so CV understates how much harder this
evaluation now is).

### What this still doesn't prove

24 hard-negative rows across 3 dates is a real improvement, not a closed
case. Every one was individually checked against news coverage for its
specific period, but that's not the same as exhaustive verification —
Bangladesh has frequent small, very locally-reported flood incidents that
don't always surface in an English-language news search. The discharge
threshold (55th–75th percentile) was chosen empirically after the top-decile
band kept rediscovering real floods; it is plausible but not certain that
every row at this moderate band is genuinely flood-free. Status: this is
the model now live, with its remaining limitation stated honestly rather
than hidden.

## Third pass: terrain-based spatial samples (in vs. just outside the flood)

The second pass added *when* hard negatives (rain happened, no flood, on a
different day). This pass adds a different, complementary signal: *where*,
within a single real flood day. Given the same day's weather, what separates
a pixel that flooded from a pixel 5-30km away that didn't? Terrain and river
discharge, not rainfall (rainfall is identical for both on that day).

Using the same supplied dataset's flood-extent raster (`target_variable.nc`,
derived from the 2 polygons in `flood_events.geojson`) and real per-pixel
discharge (`river_levels.nc`), points were sampled just inside and just
outside the flooded area on the same day, for both documented events
(2020-06-30 flood and the 2021 Cox's Bazar flash flood). Elevation came from
the supplied static raster, but **its precomputed slope field turned out to
be buggy** — bimodal (0° or 35-90°, impossible for Bangladesh's near-flat
delta) — the same defect visible in the earlier `features_table.parquet`'s
slope column (~89.98° on almost every row). Slope was recomputed from the
raw elevation grid via plain finite differences instead of trusting it.

Each sample was capped at 3 per (event, label, district) to avoid
overweighting just these 2 events, and restricted to points within ~39km of
a named district centroid for reliable attribution. This added **47 rows**
(24 positive, 23 negative) across 16 districts. Dataset is now **272 rows**
(132 positive, 140 negative; 218 train / 54 test).

### Result

| Dataset | Model | AUC | Acc | Prec | Rec | FP | FN |
|---|---|---|---|---|---|---|---|
| New held-out test (n=54) | Rebuild 1 (previously deployed) | 0.931 | 0.889 | 0.838 | 1.000 | 6 | 0 |
| New held-out test (n=54) | **Rebuild 3 (+ terrain samples)** | **0.945** | **0.926** | **0.886** | 1.000 | **4** | 0 |
| Original 34-event validation set | Rebuild 1 | 0.979 | 0.882 | 0.818 | 1.000 | 4 | 0 |
| Original 34-event validation set | **Rebuild 3** | 0.979 | **0.912** | **0.857** | 1.000 | **3** | 0 |

Fewer false alarms on the main held-out test, recall still perfect, and a
small bonus improvement on the completely unrelated 34-event set (data this
pass never touched). The most telling single number, though, is on the 47
terrain samples themselves (not a clean holdout for Rebuild 3, since most of
these rows were in its training set — but it **is** a clean, fully-unseen
test for Rebuild 1, which never saw any of this data):

**Rebuild 1 (currently deployed) scores AUC 0.560 on these — barely better
than a coin flip — and flags all 23 of the "just outside the flood zone"
points as flood risk (0% correct on that half).** Given a real flood day's
rainfall, it apparently cannot tell "2km into the flooded area" from "2km
outside it" at all; it just treats the whole region-day as flooded. That
is a genuine, previously-invisible blind spot the original tabular dataset
(one point per district per event) could never have exposed, because it
never asked the model to discriminate within a single event.

5-fold cross-validation across all 31 districts: **mean AUC 0.975 (std
0.022, range 0.937-0.996)** — lower and more variable than the previous
pass's 0.998, which is expected and a good sign, not a regression: the
dataset is now genuinely harder (within-event spatial discrimination, not
just across-event classification), and no fold collapses.

**What this doesn't prove**: the "district" label on these terrain samples
is an approximation (nearest centroid within ~39km), not a true
administrative lookup — a handful of points likely sit just across a real
district boundary from their assigned label. And evaluating Rebuild 3 on
its own training rows (the "47 terrain samples" number above) isn't a fair
generalization test for that model specifically, only for the two it never
trained on.

## Bottom line

This is a real, substantial improvement, not a cosmetic one — the mechanism
is demonstrably different (rainfall-driven vs. geography-driven), it
generalizes to districts it never saw during training, it holds up on an
independently-built test set from a different phase of this project, and —
across two further passes — it now measurably reduces false alarms on
genuinely hard cases: elevated-but-not-extreme river discharge on a
different day, and terrain-driven in/out-of-flood-zone discrimination on
the same day, the latter exposing a concrete blind spot (0.56 AUC) in the
model that was live in production. It should not be oversold as
"production-grade flood forecasting" on the strength of 272 hand-built
rows — the honest framing is "meaningfully better, methodologically sound,
with its remaining gaps (exhaustive hard-negative verification,
approximate district attribution on terrain samples) stated rather than
hidden," which is itself a stronger ML story than either the original
unvalidated model or a rebuild that hides its limitations.

## Reproduce

```bash
cd backend
python -m audit.build_training_dataset   # fetch real event data, ~10 min (free Open-Meteo APIs)
# hard negatives (audit/add_hard_negatives equivalent) require the GloFAS/DFO
# netCDF files, which are not checked into this repo - see this doc's
# "Closing the hard-negative gap" section for the method
python -m audit.train_new_model          # train + evaluate on held-out districts
python -m audit.compare_models           # old vs new, side by side, on both test sets
python -m audit.cross_validate           # 5-fold robustness check across all districts
```

Artifacts: `backend/audit/training_dataset.json` (272 rows, with `split`/`group`
columns), `backend/audit/catboost_v2.cbm` (the new model).
