"""Score a packaged model on the held-out test split and write the gate report."""

import argparse
import json
from pathlib import Path
import tarfile

import joblib
import numpy as np
from sklearn.metrics import accuracy_score, confusion_matrix, precision_score, recall_score, roc_auc_score

from dataset import load


def read_archive(path):
    with tarfile.open(path, "r:gz") as archive:
        members = {m.name.removeprefix("./"): m for m in archive.getmembers() if m.isfile()}
        model = joblib.load(archive.extractfile(members["model.joblib"]))
        metadata = json.load(archive.extractfile(members["metadata.json"]))
    return model, metadata


def evaluate(model, metadata, vectors, labels):
    scores = model.predict_proba(vectors)[:, 1]
    predictions = (scores >= metadata["threshold"]).astype(int)
    tn, fp, fn, tp = (int(n) for n in confusion_matrix(labels, predictions).ravel())
    values = {
        "recall": recall_score(labels, predictions),
        "precision": precision_score(labels, predictions, zero_division=0),
        "auc": roc_auc_score(labels, scores),
        "accuracy": accuracy_score(labels, predictions),
    }
    return {
        "modelVersion": metadata["modelVersion"],
        "threshold": metadata["threshold"],
        "testRows": len(labels),
        "churnRate": float(np.mean(labels)),
        "confusion": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "binary_classification_metrics": {k: {"value": float(v)} for k, v in values.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, required=True, help="model.tar.gz")
    parser.add_argument("--data", type=Path, required=True, help="held-out test.csv")
    parser.add_argument("--report", type=Path, required=True)
    args = parser.parse_args()
    report = evaluate(*read_archive(args.model), *load(args.data))
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2) + "\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
