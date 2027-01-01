"""
Trains a replacement CatBoost flood classifier on training_dataset.json
(built by build_training_dataset.py), using a strict district-based split so
no location's static features (elevation/slope/lat/lon) ever appear in both
train and test - directly targeting the "geography lookup table" failure
mode found in the original model (see docs/ML_MODEL_AUDIT.md).

Three disjoint groups of districts:
  - TRAIN: actually fit on
  - VALIDATION: held out from fitting, used only for early stopping
  - TEST: held out from everything until final scoring (set in
    build_training_dataset.py's TEST_DISTRICTS)

Run from backend/: python -m audit.train_new_model
Output: audit/catboost_v2.cbm, audit/catboost_v2_meta.json, prints full eval.
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier, Pool

AUDIT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = AUDIT_DIR.parent
DATASET_PATH = AUDIT_DIR / "training_dataset.json"
META_PATH = BACKEND_DIR / "models/model_meta.json"
OUTPUT_MODEL_PATH = AUDIT_DIR / "catboost_v2.cbm"

# Held out from fitting (but not test) - used only to pick the best
# iteration via early stopping, so the test districts stay completely
# untouched until the very end.
VALIDATION_DISTRICTS = {"Habiganj", "Jamalpur", "Noakhali", "Faridpur", "Rajshahi"}


def roc_auc(y_true, y_score):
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


def confusion_and_metrics(y_true, y_pred):
    tp = int(np.sum((y_true == 1) & (y_pred == 1)))
    fp = int(np.sum((y_true == 0) & (y_pred == 1)))
    tn = int(np.sum((y_true == 0) & (y_pred == 0)))
    fn = int(np.sum((y_true == 1) & (y_pred == 0)))
    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    f1 = 2 * precision * recall / (precision + recall) if (precision + recall) else float("nan")
    accuracy = (tp + tn) / len(y_true)
    return dict(tp=tp, fp=fp, tn=tn, fn=fn, precision=precision, recall=recall, f1=f1, accuracy=accuracy)


def main():
    with open(DATASET_PATH) as f:
        rows = json.load(f)
    with open(META_PATH) as f:
        feature_names = json.load(f)["feature_names"]

    df = pd.DataFrame(rows)
    is_val = df["group"].isin(VALIDATION_DISTRICTS)
    is_test = df["split"] == "test"
    is_fit = (~is_val) & (~is_test)

    X_fit, y_fit = df.loc[is_fit, feature_names], df.loc[is_fit, "label"]
    X_val, y_val = df.loc[is_val, feature_names], df.loc[is_val, "label"]
    X_test, y_test = df.loc[is_test, feature_names], df.loc[is_test, "label"]

    print(f"Fit: {len(X_fit)} rows ({y_fit.sum()} flood) across {df.loc[is_fit, 'group'].nunique()} districts")
    print(f"Validation (early stopping only): {len(X_val)} rows ({y_val.sum()} flood) across {df.loc[is_val, 'group'].nunique()} districts")
    print(f"Test (never touched until final score): {len(X_test)} rows ({y_test.sum()} flood) across {df.loc[is_test, 'group'].nunique()} districts")

    model = CatBoostClassifier(
        iterations=500,
        learning_rate=0.05,
        depth=4,
        l2_leaf_reg=6,
        auto_class_weights="Balanced",
        eval_metric="AUC",
        random_seed=42,
        verbose=False,
    )
    model.fit(
        Pool(X_fit, y_fit),
        eval_set=Pool(X_val, y_val),
        early_stopping_rounds=30,
        use_best_model=True,
    )
    print(f"\nBest iteration: {model.get_best_iteration()} (of 500)")

    model.save_model(str(OUTPUT_MODEL_PATH))
    print(f"Saved model to {OUTPUT_MODEL_PATH}")

    print("\n" + "=" * 70)
    print("FEATURE IMPORTANCE (new model)")
    print("=" * 70)
    importances = model.get_feature_importance(Pool(X_fit, y_fit))
    for name, imp in sorted(zip(feature_names, importances), key=lambda x: -x[1]):
        print(f"  {name:<15} {imp:.2f}")

    for label, X, y in [("VALIDATION districts", X_val, y_val), ("TEST districts (held out)", X_test, y_test)]:
        probs = model.predict_proba(X)[:, 1]
        y_true = y.to_numpy()
        auc = roc_auc(y_true, probs)
        y_pred = (probs >= 0.5).astype(int)
        m = confusion_and_metrics(y_true, y_pred)
        print("\n" + "=" * 70)
        print(f"EVAL ON {label} (n={len(y_true)})")
        print("=" * 70)
        print(f"  ROC-AUC:   {auc:.3f}")
        print(f"  Accuracy:  {m['accuracy']:.3f}")
        print(f"  Precision: {m['precision']:.3f}")
        print(f"  Recall:    {m['recall']:.3f}")
        print(f"  F1:        {m['f1']:.3f}")
        print(f"  Confusion: TP={m['tp']} FP={m['fp']} TN={m['tn']} FN={m['fn']}")
        pos_mean = probs[y_true == 1].mean() if (y_true == 1).any() else float("nan")
        neg_mean = probs[y_true == 0].mean() if (y_true == 0).any() else float("nan")
        print(f"  Mean probability - flood: {pos_mean:.3f}, non-flood: {neg_mean:.3f}")


if __name__ == "__main__":
    main()
