#!/usr/bin/env bash
# Save read-only AWS evidence as text. Usage: bash scripts/collect-evidence.sh [PIPELINE_EXECUTION_ARN]
# Account IDs are masked in the saved files. Read them before committing.
set -euo pipefail
cd "$(dirname "$0")/.."
: "${AWS_REGION:?Set AWS_REGION}"
export AWS_PAGER=""
stack="${PROJECT_STACK:-isp-churn-mlops}"
out=docs/evidence/aws
mkdir -p "$out"
account=$(aws sts get-caller-identity --query Account --output text)

save() {
  local name="$1"; shift
  if "$@" 2>&1 | sed "s/$account/<account>/g" > "$out/$name.txt"; then
    echo "saved $out/$name.txt"
  else
    echo "could not collect $name; see $out/$name.txt" >&2
  fi
}

execution="${1:-$(aws sagemaker list-pipeline-executions --pipeline-name "$stack-pipeline" \
  --query 'PipelineExecutionSummaries[0].PipelineExecutionArn' --output text)}"
save 01-pipeline-steps aws sagemaker list-pipeline-execution-steps --pipeline-execution-arn "$execution" \
  --query 'PipelineExecutionSteps[].{Step:StepName,Status:StepStatus,Start:StartTime,End:EndTime,Failure:FailureReason}' --output table
save 02-model-versions aws sagemaker list-model-packages --model-package-group-name "$stack-registry" \
  --query 'ModelPackageSummaryList[].{Version:ModelPackageVersion,Approval:ModelApprovalStatus,Status:ModelPackageStatus,Created:CreationTime}' --output table
save 03-endpoint aws sagemaker describe-endpoint --endpoint-name "$stack" \
  --query '{Name:EndpointName,Status:EndpointStatus,Config:EndpointConfigName,Updated:LastModifiedTime}' --output table
save 04-endpoint-auth python3 scripts/call_api.py endpoint
save 05-brief-success python3 scripts/call_api.py brief events/at-risk.json
save 06-brief-injection python3 scripts/call_api.py brief events/prompt-injection.json
