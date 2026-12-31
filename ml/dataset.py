"""Read a churn CSV into model inputs and labels."""

import csv

from features import NUMERIC, to_vector, validate


def load(path):
    vectors, labels = [], []
    with open(path, newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            features = {name: kind(row[name]) for name, (kind, _, _) in NUMERIC.items()}
            features["contract"] = row["contract"]
            vectors.append(to_vector(validate(features)))
            labels.append(int(row["churned"]))
    if set(labels) != {0, 1}:
        raise ValueError(f"{path} must contain both churned and retained customers")
    return vectors, labels
