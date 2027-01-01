"""
Robustness check: is the 0.99 AUC from train_new_model.py a real, stable
result, or did one manually-chosen train/test district split happen to be
favorable? Runs proper group k-fold cross-validation over ALL districts
(every district takes a turn as held-out test), not just the single
hand-picked split, and reports the AUC distribution across folds.

Run from backend/: python -m audit.cross_validate
"""
import json
import random
from pathlib import Path

import numpy as np
import pandas as pd
from catboost import CatBoostClassifier, Pool

AUDIT_DIR = Path(__file__).resolve().parent
BACKEND_DIR = AUDIT_DIR.parent
DATASET_PATH = AUDIT_DIR / "training_dataset.json"
META_PATH = BACKEND_DIR / "models/model_meta.json"

N_FOLDS = 5
SEED = 42


def roc_auc(y_true, y_score):
    pos = [s for y, s in zip(y_true, y_score) if y == 1]
    neg = [s for y, s in zip(y_true, y_score) if y == 0]
    if not pos or not neg:
        return None
    count = 0
    for p in pos:
        for n in neg:
            count += 1 if p > n else (0.5 if p == n else 0)
    return count / (len(pos) * len(neg))


def main():
    with open(DATASET_PATH) as f:
        rows = json.load(f)
    with open(META_PATH) as f:
        feature_names = json.load(f)["feature_names"]

    df = pd.DataFrame(rows)
    districts = sorted(df["group"].unique())
    print(f"{len(districts)} unique districts, {len(df)} total rows")

    rng = random.Random(SEED)
    shuffled = districts[:]
    rng.shuffle(shuffled)
    folds = [shuffled[i::N_FOLDS] for i in range(N_FOLDS)]

    aucs = []
    for i, test_districts in enumerate(folds):
        test_mask = df["group"].isin(test_districts)
        train_mask = ~test_mask
        X_train, y_train = df.loc[train_mask, feature_names], df.loc[train_mask, "label"]
        X_test, y_test = df.loc[test_mask, feature_names], df.loc[test_mask, "label"]

        if y_test.nunique() < 2:
            print(f"Fold {i+1}: {test_districts} - skipped (only one class in test fold)")
            continue

        model = CatBoostClassifier(
            iterations=200, learning_rate=0.05, depth=4, l2_leaf_reg=6,
            auto_class_weights="Balanced", random_seed=SEED, verbose=False,
        )
        model.fit(Pool(X_train, y_train))
        probs = model.predict_proba(X_test)[:, 1]
        auc = roc_auc(y_test.to_numpy(), probs)
        aucs.append(auc)
        print(f"Fold {i+1}: test districts={test_districts} "
              f"(n={len(y_test)}, {int(y_test.sum())} flood) -> AUC={auc:.3f}")

    print(f"\nMean AUC across {len(aucs)} folds: {np.mean(aucs):.3f}  (std: {np.std(aucs):.3f}, min: {min(aucs):.3f}, max: {max(aucs):.3f})")


if __name__ == "__main__":
    main()
