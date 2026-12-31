"""Apply the release gate locally. Exit 0 to register, exit 1 to reject.

The SageMaker pipeline builds its Condition step from the same config/gate.json,
so a model rejected here is rejected in the cloud for the same reason.
"""

import argparse
import json
from pathlib import Path
import sys

GATE = Path(__file__).resolve().parents[1] / "config/gate.json"


def check(report, gate):
    metrics = report["binary_classification_metrics"]
    return [
        (name, metrics[name]["value"], rule["minimum"], metrics[name]["value"] >= rule["minimum"])
        for name, rule in gate["metrics"].items()
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--gate", type=Path, default=GATE)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    results = check(report, json.loads(args.gate.read_text()))
    print(f"Release gate for {report['modelVersion']}")
    for name, value, minimum, passed in results:
        print(f"  {'PASS' if passed else 'FAIL'}  {name:<9} {value:.3f}  (minimum {minimum:.2f})")
    if not all(passed for *_, passed in results):
        print("REJECTED: the model is not registered.")
        sys.exit(1)
    print("ACCEPTED: the model may be registered as PendingManualApproval.")


if __name__ == "__main__":
    main()
