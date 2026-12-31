#!/usr/bin/env bash
# Build both images, then train, evaluate, gate and serve inside them, as SageMaker does.
# Adapted from the workshop's container test.
set -euo pipefail
cd "$(dirname "$0")/.."
# Optional: extra trusted certificates for the build, for networks that inspect TLS.
ca_flags=()
if [[ -n "${PROJECT_CA_BUNDLE:-}" ]]; then
  if [[ ! -r "$PROJECT_CA_BUNDLE" ]]; then
    echo "PROJECT_CA_BUNDLE is not a readable file: $PROJECT_CA_BUNDLE" >&2
    exit 2
  fi
  ca_flags=(--secret "id=ca,src=$PROJECT_CA_BUNDLE")
fi
scratch=$(mktemp -d "${TMPDIR:-/tmp}/churn-smoke.XXXXXX")
container=""
cleanup() {
  [[ -z "$container" ]] || docker stop "$container" >/dev/null 2>&1 || true
  rm -rf -- "$scratch"
}
trap cleanup EXIT

for target in training serving; do
  # shellcheck disable=SC2086  # optional extra build flags
  docker build --platform linux/amd64 ${DOCKER_BUILD_FLAGS:-} ${ca_flags[@]+"${ca_flags[@]}"} --target "$target" -t "churn:ci-$target" .
done

mkdir -p "$scratch"/{train,test,model,archive,evaluation}
cp data/train.csv "$scratch/train/"
cp data/test.csv "$scratch/test/"
run=(docker run --rm --platform linux/amd64 --network none)
# Same command, paths and variables as the TrainModel step in scripts/pipeline-definition.py.
"${run[@]}" --entrypoint bash -v "$scratch/train:/opt/ml/processing/train:ro" \
  -v "$scratch/archive:/opt/ml/processing/model" -e PROJECT_MODEL_VERSION=ci-smoke \
  -e PROJECT_DATA_DIR=/opt/ml/processing/train -e PROJECT_MODEL_DIR=/tmp/model churn:ci-training \
  -c "mkdir -p /tmp/model && python /opt/program/train.py && tar -czf /opt/ml/processing/model/model.tar.gz -C /tmp/model model.joblib metadata.json"
tar -xzf "$scratch/archive/model.tar.gz" -C "$scratch/model"
"${run[@]}" --entrypoint python -v "$scratch/archive:/opt/ml/processing/model:ro" \
  -v "$scratch/test:/opt/ml/processing/data:ro" -v "$scratch/evaluation:/opt/ml/processing/evaluation" \
  churn:ci-training /opt/program/evaluate.py --model /opt/ml/processing/model/model.tar.gz \
  --data /opt/ml/processing/data/test.csv --report /opt/ml/processing/evaluation/evaluation.json
python3 ml/gate.py "$scratch/evaluation/evaluation.json"

container=$(docker run --rm -d --platform linux/amd64 -p 127.0.0.1::8080 \
  -v "$scratch/model:/opt/ml/model:ro" churn:ci-serving serve)
url="http://$(docker port "$container" 8080/tcp | head -n 1)"
for _ in {1..30}; do
  curl -fsS --max-time 2 "$url/ping" >/dev/null 2>&1 && break
  sleep 1
done
reply=$(curl -fsS --max-time 5 -H 'Content-Type: application/json' --data-binary @events/features.json "$url/invocations")
echo "$reply"
[[ "$reply" == *'"modelVersion": "ci-smoke"'* ]]
status=$(curl -sS --max-time 5 -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' \
  --data-binary @events/features-invalid.json "$url/invocations")
[[ "$status" == 400 ]]
echo "Container contract passed: train, evaluate, gate, versioned inference, HTTP 400 for bad input."
