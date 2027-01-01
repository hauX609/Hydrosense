"""
Evaluates the shipped CatBoost model (backend/models/catboost_multi.cbm)
against the real-world event dataset built by build_real_validation_set.py.

No sklearn dependency - computes confusion matrix, precision/recall/F1,
and ROC-AUC (Mann-Whitney U formulation) by hand to keep this self-contained.

Run from backend/: python -m audit.evaluate_real_events
(needs catboost, pandas, numpy - already in requirements.txt)
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier

AUDIT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = AUDIT_DIR.parent
MODEL_PATH = BACKEND_DIR / "models/catboost_multi.cbm"
META_PATH = BACKEND_DIR / "models/model_meta.json"
DATASET_PATH = AUDIT_DIR / "real_events_dataset.json"
RESULTS_PATH = AUDIT_DIR / "real_events_results.csv"

LOW_RISK_THRESHOLD = 0.3
MEDIUM_RISK_THRESHOLD = 0.6


def roc_auc(y_true, y_score):
    """Mann-Whitney U formulation - no sklearn needed."""
    pos = [s for y, s in zip(y_true, y_score) if y == 1]
    neg = [s for y, s in zip(y_true, y_score) if y == 0]
    if not pos or not neg:
        return float("nan")
    count = 0
    for p in pos:
        for n in neg:
            if p > n:
                count += 1
            elif p == n:
                count += 0.5
    return count / (len(pos) * len(neg))


def main():
    with open(DATASET_PATH) as f:
        rows = json.load(f)

    with open(META_PATH) as f:
        feature_names = json.load(f)["feature_names"]

    model = CatBoostClassifier()
    model.load_model(str(MODEL_PATH))

    df = pd.DataFrame(rows)
    X = df[feature_names]
    y_true = df["label"].to_numpy()

    probs = model.predict_proba(X)[:, 1]
    df["flood_probability"] = probs
    df["risk_level"] = pd.cut(
        probs, bins=[-0.01, LOW_RISK_THRESHOLD, MEDIUM_RISK_THRESHOLD, 1.01],
        labels=["Low", "Medium", "High"],
    )
    df["is_flood_predicted"] = df["risk_level"] != "Low"
    y_pred = df["is_flood_predicted"].to_numpy()

    tp = int(np.sum((y_true == 1) & (y_pred == 1)))
    fp = int(np.sum((y_true == 0) & (y_pred == 1)))
    tn = int(np.sum((y_true == 0) & (y_pred == 0)))
    fn = int(np.sum((y_true == 1) & (y_pred == 0)))

    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else float("nan")
    accuracy = (tp + tn) / len(y_true)
    auc = roc_auc(y_true, probs)

    print("=" * 70)
    print(f"REAL-WORLD VALIDATION - {len(rows)} events ({int(y_true.sum())} flood, {int((1 - y_true).sum())} non-flood)")
    print("=" * 70)
    print("\nPer-event predictions:\n")
    print(df[["nickname", "event_date", "label", "flood_probability", "risk_level", "is_flood_predicted"]]
          .sort_values("label", ascending=False)
          .to_string(index=False))

    print("\n" + "=" * 70)
    print("CONFUSION MATRIX (threshold: is_flood_predicted, i.e. risk_level != Low)")
    print("=" * 70)
    print(f"                 Predicted Flood   Predicted No-Flood")
    print(f"  Actual Flood        {tp:>3} (TP)           {fn:>3} (FN)")
    print(f"  Actual No-Flood     {fp:>3} (FP)           {tn:>3} (TN)")

    print("\n" + "=" * 70)
    print("METRICS")
    print("=" * 70)
    print(f"  Accuracy:  {accuracy:.3f}")
    print(f"  Precision: {precision:.3f}")
    print(f"  Recall:    {recall:.3f}")
    print(f"  F1:        {f1:.3f}")
    print(f"  ROC-AUC:   {auc:.3f}")

    print("\n" + "=" * 70)
    print("PROBABILITY SEPARATION (does the model actually separate the classes?)")
    print("=" * 70)
    pos_probs = df[df.label == 1].flood_probability
    neg_probs = df[df.label == 0].flood_probability
    print(f"  Flood events     - mean p: {pos_probs.mean():.3f}  median p: {pos_probs.median():.3f}  min/max: {pos_probs.min():.3f}/{pos_probs.max():.3f}")
    print(f"  Non-flood events - mean p: {neg_probs.mean():.3f}  median p: {neg_probs.median():.3f}  min/max: {neg_probs.min():.3f}/{neg_probs.max():.3f}")

    df.to_csv(RESULTS_PATH, index=False)
    print(f"\nFull results written to {RESULTS_PATH}")


if __name__ == "__main__":
    main()
