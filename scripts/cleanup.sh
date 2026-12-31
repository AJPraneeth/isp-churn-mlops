#!/usr/bin/env bash
# Delete every AWS resource this project created. Usage: bash scripts/cleanup.sh STACK_NAME
# The stack name is typed in full to confirm. The GitHub OIDC provider is left, as other repos may use it.
set -euo pipefail
: "${AWS_REGION:?Set AWS_REGION}"
: "${PROJECT_ACCOUNT_ID:?Set PROJECT_ACCOUNT_ID}"
export AWS_PAGER=""
stack="${PROJECT_STACK:-isp-churn-mlops}"
if [[ "${1:-}" != "$stack" ]]; then
  echo "This deletes the endpoint, models, bucket and images of '$stack'. Confirm with: bash scripts/cleanup.sh $stack" >&2
  exit 2
fi
if [[ "$(aws sts get-caller-identity --query Account --output text)" != "$PROJECT_ACCOUNT_ID" ]]; then
  echo "The signed-in AWS account does not match PROJECT_ACCOUNT_ID." >&2
  exit 2
fi
exists() { aws cloudformation describe-stacks --stack-name "$1" >/dev/null 2>&1; }
drop() {
  exists "$1" || return 0
  echo "Deleting $1"
  aws cloudformation delete-stack --stack-name "$1"
  aws cloudformation wait stack-delete-complete --stack-name "$1"
}

drop "$stack"          # endpoint first: it is the only resource billed by the hour
drop "$stack-app"
drop "$stack-studio"
drop "$stack-pipeline"
if exists "$stack-registry"; then
  for arn in $(aws sagemaker list-model-packages --model-package-group-name "$stack-registry" \
      --query 'ModelPackageSummaryList[].ModelPackageArn' --output text); do
    aws sagemaker delete-model-package --model-package-name "$arn"
  done
  drop "$stack-registry"
fi
drop "$stack-github-iam"
if exists "$stack-assets"; then
  bucket=$(aws cloudformation describe-stacks --stack-name "$stack-assets" \
    --query "Stacks[0].Outputs[?OutputKey=='ArtifactBucket'].OutputValue | [0]" --output text)
  aws s3 rm "s3://$bucket" --recursive --only-show-errors
  drop "$stack-assets"
fi
echo "Endpoints still running with this name (should be empty):"
aws sagemaker list-endpoints --name-contains "$stack" --query 'Endpoints[].EndpointName' --output text
