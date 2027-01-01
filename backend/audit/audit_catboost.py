"""
Black-box audit of the shipped CatBoost flood model.

Reads backend/models/catboost_multi.cbm + model_meta.json only - no training
data or training code is required or used. This exists because the original
CatBoost training notebook/script and dataset were lost; this script is the
only current tool for inspecting the deployed model's actual behavior.

Run from the backend/ directory (same deps as requirements.txt):
    python -m audit.audit_catboost
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier

BACKEND_ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = BACKEND_ROOT / "models" / "catboost_multi.cbm"
META_PATH = BACKEND_ROOT / "models" / "model_meta.json"
TEST_DATA_PATH = BACKEND_ROOT / "test_data.json"

LOW_RISK_THRESHOLD = 0.3
MEDIUM_RISK_THRESHOLD = 0.6


def load():
    with open(META_PATH) as f:
        meta = json.load(f)
    feature_names = meta["feature_names"]

    model = CatBoostClassifier()
    model.load_model(str(MODEL_PATH))

    with open(TEST_DATA_PATH) as f:
        base_sample = json.load(f)

    return model, feature_names, base_sample


def predict_one(model, feature_names, row: dict) -> float:
    df = pd.DataFrame([row], columns=feature_names)
    df = df.replace([np.inf, -np.inf], np.nan).fillna(0.0)
    return float(model.predict_proba(df)[0][1])


def section(title):
    print("\n" + "=" * 70)
    print(title)
    print("=" * 70)


def run_feature_importance(model, feature_names):
    section("1. FEATURE IMPORTANCE (PredictionValuesChange, no data needed)")
    importances = model.get_feature_importance()
    ranked = sorted(zip(feature_names, importances), key=lambda x: -x[1])
    for name, imp in ranked:
        bar = "#" * int(imp / 2)
        print(f"  {name:15s} {imp:6.2f}  {bar}")
    return ranked


def run_monotonicity_sweeps(model, feature_names, base_sample):
    section("2. MONOTONICITY SWEEPS (does risk move the physically expected way?)")

    sweeps = [
        ("precip_1d", 0, 300, 7, "up"),
        ("precip_3d", 0, 500, 7, "up"),
        ("precip_7d", 0, 800, 7, "up"),
        ("precip_14d", 0, 1200, 7, "up"),
        ("dis_last", 0, 10000, 7, "up"),
        ("dis_trend_3", -2000, 2000, 7, "up"),
        ("elevation", 0, 200, 7, "down"),
        ("slope", 0, 30, 7, "down_or_flat"),
        ("dayofyear", 1, 365, 7, "unclear"),
    ]

    results = {}
    flags = []

    for feat, lo, hi, steps, expected in sweeps:
        row = dict(base_sample)
        probs = []
        values = np.linspace(lo, hi, steps)
        for v in values:
            row[feat] = float(v)
            probs.append(predict_one(model, feature_names, row))
        results[feat] = (values, probs)

        diffs = np.diff(probs)
        if np.all(diffs >= -1e-9):
            direction = "up"
        elif np.all(diffs <= 1e-9):
            direction = "down"
        else:
            direction = "non-monotonic"

        print(f"\n  {feat}  (sweep {lo} -> {hi}, expected: {expected})")
        for v, p in zip(values, probs):
            print(f"    {v:10.1f} -> p(flood)={p:.4f}")
        print(f"    => observed shape: {direction}")

        bad = (expected == "up" and direction != "up") or (
            expected == "down" and direction != "down"
        )
        if bad:
            flags.append(f"{feat}: expected monotonic {expected}, got {direction}")

    return results, flags


def run_edge_cases(model, feature_names, base_sample):
    section("3. EDGE / ROBUSTNESS CASES")

    cases = {
        "negative precip_7d": {**base_sample, "precip_7d": -50.0},
        "extreme precip_7d (5000mm)": {**base_sample, "precip_7d": 5000.0},
        "lat out of Bangladesh range (0)": {**base_sample, "lat": 0.0},
        "lat way out of range (90)": {**base_sample, "lat": 90.0},
        "lon way out of range (-180)": {**base_sample, "lon": -180.0},
        "negative elevation (-10, below sea level)": {**base_sample, "elevation": -10.0},
        "zero discharge": {**base_sample, "dis_last": 0.0, "dis_trend_3": 0.0},
        "all zeros": {k: 0.0 for k in feature_names},
        "NaN precip_7d (simulates missing upstream data)": {
            **base_sample,
            "precip_7d": float("nan"),
        },
    }

    flags = []
    for label, row in cases.items():
        try:
            p = predict_one(model, feature_names, row)
            print(f"  {label:45s} -> p(flood)={p:.4f}")
            if not (0.0 <= p <= 1.0):
                flags.append(f"{label}: probability out of [0,1] range: {p}")
        except Exception as e:
            print(f"  {label:45s} -> ERROR: {e}")
            flags.append(f"{label}: raised {type(e).__name__}: {e}")

    return flags


def run_calibration_check(model, feature_names, base_sample):
    section("4. 'CONFIDENCE' METRIC SANITY CHECK (confidence = |p-0.5|*2)")
    row = dict(base_sample)
    for precip7 in [0, 100, 200, 300, 500, 800]:
        row["precip_7d"] = float(precip7)
        p = predict_one(model, feature_names, row)
        conf = abs(p - 0.5) * 2
        print(f"    precip_7d={precip7:5d} -> p={p:.4f}  confidence={conf:.4f}")
    print(
        "  Note: this 'confidence' is purely a restatement of how far p is from 0.5 -\n"
        "  it is NOT a calibration or uncertainty estimate (no Platt scaling, no\n"
        "  ensemble variance, no conformal interval)."
    )


def run_threshold_consistency_check():
    section("5. RISK THRESHOLD CONSISTENCY (config.py vs predictor.py)")
    print(f"  config.py  LOW_RISK_THRESHOLD    = {LOW_RISK_THRESHOLD}")
    print(f"  config.py  MEDIUM_RISK_THRESHOLD = {MEDIUM_RISK_THRESHOLD}")
    print("  predictor._calculate_risk_level(): p < 0.3 -> Low, p < 0.6 -> Medium, else High")
    print(
        "  Flag: is_flood_predicted uses a separate cutoff (p >= 0.5), which sits\n"
        "  INSIDE the 'Medium' band (0.3-0.6). A location can be risk_level='Medium'\n"
        "  with is_flood_predicted=True or False inconsistently."
    )


def main():
    model, feature_names, base_sample = load()
    print(f"Loaded model from {MODEL_PATH}")
    print(f"Features ({len(feature_names)}): {feature_names}")
    print(f"Base sample (from test_data.json): {base_sample}")

    ranked = run_feature_importance(model, feature_names)
    _, mono_flags = run_monotonicity_sweeps(model, feature_names, base_sample)
    edge_flags = run_edge_cases(model, feature_names, base_sample)
    run_calibration_check(model, feature_names, base_sample)
    run_threshold_consistency_check()

    section("SUMMARY OF FLAGS")
    all_flags = mono_flags + edge_flags
    if not all_flags:
        print("  No monotonicity or robustness flags raised.")
    else:
        for f in all_flags:
            print(f"  - {f}")

    print("\nTop 3 most important features:", [n for n, _ in ranked[:3]])


if __name__ == "__main__":
    main()
