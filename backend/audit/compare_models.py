"""
Direct before/after comparison: old shipped model vs. new model, each
evaluated on (a) the new district-held-out test split and (b) the original
34-event real-world validation set - so neither model has an unfair
"home turf" advantage on a set built around it.

Run from backend/: python -m audit.compare_models
"""
import json
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier

AUDIT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = AUDIT_DIR.parent
OLD_MODEL_PATH = BACKEND_DIR / "models/catboost_multi.cbm"
NEW_MODEL_PATH = AUDIT_DIR / "catboost_v2.cbm"
META_PATH = BACKEND_DIR / "models/model_meta.json"


def roc_auc(y_true, y_score):
    pos = [s for y, s in zip(y_true, y_score) if y == 1]
    neg = [s for y, s in zip(y_true, y_score) if y == 0]
    if not pos or not neg:
        return float("nan")
    count = 0
    for p in pos:
        for n in neg:
            count += 1 if p > n else (0.5 if p == n else 0)
    return count / (len(pos) * len(neg))


def evaluate(model, X, y_true):
    probs = model.predict_proba(X)[:, 1]
    auc = roc_auc(y_true, probs)
    y_pred = (probs >= 0.5).astype(int)
    tp = int(np.sum((y_true == 1) & (y_pred == 1)))
    fp = int(np.sum((y_true == 0) & (y_pred == 1)))
    tn = int(np.sum((y_true == 0) & (y_pred == 0)))
    fn = int(np.sum((y_true == 1) & (y_pred == 0)))
    precision = tp / (tp + fp) if (tp + fp) else float("nan")
    recall = tp / (tp + fn) if (tp + fn) else float("nan")
    accuracy = (tp + tn) / len(y_true)
    pos_mean = probs[y_true == 1].mean() if (y_true == 1).any() else float("nan")
    neg_mean = probs[y_true == 0].mean() if (y_true == 0).any() else float("nan")
    return dict(auc=auc, accuracy=accuracy, precision=precision, recall=recall,
                tp=tp, fp=fp, tn=tn, fn=fn, pos_mean=pos_mean, neg_mean=neg_mean)


def main():
    with open(META_PATH) as f:
        feature_names = json.load(f)["feature_names"]

    old_model = CatBoostClassifier()
    old_model.load_model(str(OLD_MODEL_PATH))
    new_model = CatBoostClassifier()
    new_model.load_model(str(NEW_MODEL_PATH))

    with open(AUDIT_DIR / "training_dataset.json") as f:
        training_rows = json.load(f)
    df_new_test = pd.DataFrame([r for r in training_rows if r["split"] == "test"])

    with open(AUDIT_DIR / "real_events_dataset.json") as f:
        old_rows = json.load(f)
    df_old_set = pd.DataFrame(old_rows)

    datasets = [
        ("NEW held-out test districts (n=44, never trained on)", df_new_test),
        ("ORIGINAL 34-event validation set", df_old_set),
    ]

    print(f"{'Dataset':<50}{'Model':<10}{'AUC':>7}{'Acc':>7}{'Prec':>7}{'Rec':>7}{'TP':>5}{'FP':>5}{'TN':>5}{'FN':>5}")
    print("-" * 103)
    for name, df in datasets:
        X = df[feature_names]
        y = df["label"].to_numpy()
        for model_name, model in [("OLD", old_model), ("NEW", new_model)]:
            m = evaluate(model, X, y)
            print(f"{name:<50}{model_name:<10}{m['auc']:>7.3f}{m['accuracy']:>7.3f}{m['precision']:>7.3f}"
                  f"{m['recall']:>7.3f}{m['tp']:>5}{m['fp']:>5}{m['tn']:>5}{m['fn']:>5}")
        print()


if __name__ == "__main__":
    main()
