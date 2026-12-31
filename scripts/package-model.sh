#!/usr/bin/env bash
# Train, package, evaluate and gate one model on this machine. Costs nothing.
# Usage: bash scripts/package-model.sh VERSION [--shuffle-labels]
set -euo pipefail
cd "$(dirname "$0")/.."
version="${1:?Usage: bash scripts/package-model.sh VERSION [--shuffle-labels]}"
out="artifacts/$version"
python3 ml/train.py --version "$version" --model-dir "$out/model" "${@:2}"
tar -czf "$out/model.tar.gz" -C "$out/model" model.joblib metadata.json
python3 ml/evaluate.py --model "$out/model.tar.gz" --data data/test.csv --report "$out/evaluation.json"
python3 ml/gate.py "$out/evaluation.json"
