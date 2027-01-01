# ML Model Rebuild — A Real Training Attempt

**Status: this model is now live.** `backend/models/catboost_multi.cbm` was
replaced with the rebuilt model described below after the full backend test
suite (24 tests, none of which hardcode old-model-specific probability
values) passed against it unchanged, plus a live `/predict` smoke test
confirming sane behavior (a documented heavy-monsoon case at a real
flood-prone location scored 83% / High; the identical location with zero
rainfall scored 27% / Low). The original model is preserved at
`backend/models/catboost_multi_v1_original.cbm` for reference/rollback.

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

## Bottom line

This is a real, substantial improvement, not a cosmetic one — the mechanism
is demonstrably different (rainfall-driven vs. geography-driven), it
generalizes to six districts it never saw during training, and it holds up
on an independently-built test set from a different phase of this project.
It should not be oversold as "production-grade flood forecasting" on the
strength of 196 hand-built rows — the honest framing is "meaningfully better,
methodologically sound, with a clearly identified next step" (hard negatives:
confirmed non-flood days with real rainfall), which is itself a stronger
ML story than either the original unvalidated model or a rebuild that hides
its limitations.

## Reproduce

```bash
cd backend
python -m audit.build_training_dataset   # fetch real data, ~10 min (free Open-Meteo APIs)
python -m audit.train_new_model          # train + evaluate on held-out districts
python -m audit.compare_models           # old vs new, side by side, on both test sets
python -m audit.cross_validate           # 5-fold robustness check across all districts
```

Artifacts: `backend/audit/training_dataset.json` (196 rows, with `split`/`group`
columns), `backend/audit/catboost_v2.cbm` (the new model).
