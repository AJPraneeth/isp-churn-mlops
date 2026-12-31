#!/usr/bin/env bash
# Deploy the retention brief API. Usage: bash scripts/deploy-app.sh [--allow-simulation]
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AWS_REGION:?Set AWS_REGION}"
: "${PROJECT_ACCOUNT_ID:?Set PROJECT_ACCOUNT_ID to your AWS account ID}"
export AWS_PAGER=""
stack="${PROJECT_STACK:-isp-churn-mlops}"
simulation=false
[[ "${1:-}" == --allow-simulation ]] && simulation=true

if [[ "$(aws sts get-caller-identity --query Account --output text)" != "$PROJECT_ACCOUNT_ID" ]]; then
  echo "The signed-in AWS account does not match PROJECT_ACCOUNT_ID." >&2
  exit 2
fi
bucket=$(aws cloudformation describe-stacks --stack-name "$stack-assets" \
  --query "Stacks[0].Outputs[?OutputKey=='ArtifactBucket'].OutputValue | [0]" --output text)

rm -rf build/lambda && mkdir -p build/lambda
cp app/*.py ml/features.py build/lambda/   # features.py is the shared input contract
aws cloudformation package --template-file infra/app.yaml --s3-bucket "$bucket" \
  --s3-prefix app --output-template-file build/app.yaml >/dev/null
aws cloudformation deploy --template-file build/app.yaml --stack-name "$stack-app" \
  --capabilities CAPABILITY_IAM --no-fail-on-empty-changeset \
  --parameter-overrides "ChurnEndpointName=$stack" "AllowSimulation=$simulation" \
  "InferenceProfilePrefix=${BEDROCK_PROFILE_PREFIX:-global}" \
  "FoundationModelName=${BEDROCK_MODEL_NAME:-anthropic.claude-haiku-5-5}"
aws cloudformation describe-stacks --stack-name "$stack-app" \
  --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output table
