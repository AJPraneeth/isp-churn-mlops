"""Train the churn classifier and write a self-describing model artifact.

The decision threshold is chosen from out-of-fold predictions on the training
split and saved with the model. The test split is never read here; only
evaluate.py sees it.
"""

import argparse
import hashlib
import json
import os
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import precision_recall_curve
from sklearn.model_selection import StratifiedKFold, cross_val_predict
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from dataset import load

ROOT = Path(__file__).resolve().parents[1]
TARGET_RECALL = 0.80  # above the release minimum, leaving room for sampling error


def choose_threshold(labels, scores):
    """Highest threshold that still reaches the target recall."""
    _, recall, thresholds = precision_recall_curve(labels, scores)
    return float(thresholds[recall[:-1] >= TARGET_RECALL].max())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", nargs="?", default="train", choices=["train"])
    parser.add_argument("--data-dir", type=Path, default=os.getenv("PROJECT_DATA_DIR", ROOT / "data"))
    parser.add_argument("--model-dir", type=Path, default=os.getenv("PROJECT_MODEL_DIR", ROOT / "artifacts/model"))
    parser.add_argument("--version", default=os.getenv("PROJECT_MODEL_VERSION", "local"))
    parser.add_argument("--shuffle-labels", action="store_true",
                        help="deliberately train a useless model for the failed-gate test")
    args = parser.parse_args()
    data_dir, model_dir = Path(args.data_dir), Path(args.model_dir)

    X_train, y_train = load(data_dir / "train.csv")
    if args.shuffle_labels:
        y_train = np.random.default_rng(0).permutation(y_train)

    model = make_pipeline(StandardScaler(), LogisticRegression(max_iter=1000, random_state=42))
    folds = StratifiedKFold(n_splits=5, shuffle=True, random_state=42)
    held_out_scores = cross_val_predict(model, X_train, y_train, cv=folds, method="predict_proba")[:, 1]
    threshold = choose_threshold(y_train, held_out_scores)
    model.fit(X_train, y_train)

    metadata = {
        "modelVersion": args.version,
        "threshold": threshold,
        "trainingRows": len(y_train),
        "trainingDataSha256": hashlib.sha256((data_dir / "train.csv").read_bytes()).hexdigest(),
        "scikitLearn": sklearn.__version__,
    }
    model_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump(model, model_dir / "model.joblib")
    (model_dir / "metadata.json").write_text(json.dumps(metadata, indent=2) + "\n")
    print(json.dumps(metadata, indent=2))


if __name__ == "__main__":
    main()
