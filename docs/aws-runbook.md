# AWS runbook

Allow a few hours the first time. The SageMaker endpoint is billed for every hour it exists, even when idle, so do steps 4 to 7 in one sitting and then clean up.

## 1. Prepare

You need AWS CLI v2, Docker with Buildx, Python 3.13 and a GitHub repository whose `main` branch holds this code.

```bash
export AWS_PROFILE=your-profile
export AWS_REGION=us-east-1
export PROJECT_ACCOUNT_ID=123456789012
aws sts get-caller-identity
```

- In **Service Quotas → Amazon SageMaker**, check at least 1 for `ml.t3.medium` processing job usage (training and evaluation both use it) and `ml.t2.medium` endpoint usage. New accounts can have 0, and increases take time, so **check this first**. Any update to a live endpoint needs an endpoint quota of 2.
- To use other sizes, set `PROJECT_TRAINING_INSTANCE_TYPE`, `PROJECT_EVALUATION_INSTANCE_TYPE` or `PROJECT_INSTANCE_TYPE`.
- In the **Bedrock console → Playground**, send one message to the model you plan to use (default: Claude Haiku 5.5). This shows whether your account needs a use case form or has a token limit. To use another model, set `BEDROCK_PROFILE_PREFIX` and `BEDROCK_MODEL_NAME` before running `scripts/deploy-app.sh`.
- Set an AWS Budgets alert.

## 2. Build a candidate

```bash
bash scripts/deploy.sh churn-v1
```

It prints a pipeline execution ARN. In SageMaker Studio, open the domain `isp-churn-mlops-studio` with the profile `project-reviewer` and watch the run.

📸 *Pipeline graph, all steps green.*

**Optional: a rejected run in the cloud.** The assessment asks only for the local test, but this costs little:

```bash
aws sagemaker start-pipeline-execution --pipeline-name isp-churn-mlops-pipeline \
  --pipeline-parameters Name=MinimumRecall,Value=0.99
```

📸 *Graph ending at `RejectBelowThreshold`, with no new registry version.*

## 3. Connect GitHub (once)

GitHub includes numeric IDs in the subject for repositories created after 15 July 2026:

```bash
subject=$(gh api repos/OWNER/REPO \
  --jq '"repo:\(.owner.login)@\(.owner.id)/\(.name)@\(.id):ref:refs/heads/main"')
bash scripts/setup-github-iam.sh "$subject"
```

For an older repository use `repo:OWNER/REPO:ref:refs/heads/main`. Under **Settings → Secrets and variables → Actions → Variables**, add:

| Variable | Value from the script output |
|---|---|
| `AWS_DEPLOY_ROLE_ARN` | `GitHubDeployRoleArn` |
| `AWS_MODEL_EXECUTION_ROLE_ARN` | `ModelExecutionRoleArn` |
| `AWS_REGION` | `ProjectRegion` |
| `PROJECT_ACCOUNT_ID` | `ProjectAccountId` |
| `PROJECT_STACK` | `ProjectStack` |

## 4. Approve and deploy

In Studio, open **Models → Registered models → isp-churn-mlops-registry**, review the metrics, and approve the version. Copy its ARN.

📸 *The version before approval, and after.*

In GitHub, open **Actions → Deploy approved SageMaker release → Run workflow**, paste the ARN and leave `rollback_demo` off.

📸 *The successful run, showing the returned `modelVersion`.*

## 5. Deploy and call the application

```bash
bash scripts/deploy-app.sh --allow-simulation    # simulation is for the demo only
uv sync && source .venv/bin/activate
python scripts/call_api.py endpoint
python scripts/call_api.py brief events/at-risk.json
bash scripts/collect-evidence.sh                 # saves text evidence, account ID masked
```

A live brief has `"briefSource": "foundation_model"`. If you see `template` instead, look for `brief_failed` in the Lambda log; the error code names the cause.

## 6. Optional: rollback drill

Build and approve `churn-v2` as in steps 2 and 4, then run the deployment workflow with `rollback_demo` **on**. The alarm threshold is set to 1 microsecond on purpose so that it always fires. CloudFormation ends in `UPDATE_ROLLBACK_COMPLETE`, and the workflow passes only if `churn-v1` is serving again.

## 7. Five-minute demo

| Time | Show | Say |
|---|---|---|
| 0:00 | Architecture diagram | The use case and who uses it |
| 0:30 | Pipeline graph, registry approval, deployment run | Build, approval and deployment are separate |
| 1:30 | `call_api.py endpoint` | 403 without credentials, 200 with them, same `modelVersion` as approved |
| 2:15 | `call_api.py brief events/at-risk.json`, then the Lambda log | PII was found and masked; the brief is live from Bedrock |
| 3:15 | `call_api.py brief events/prompt-injection.json` | The injected instruction never becomes a refund offer |
| 3:45 | Same command with `--simulate unsafe_output`, then `--simulate model_down` | The fault is simulated; the checks and fallback are real |
| 4:30 | `docs/evidence/local/gate-reject.txt` | A bad model is never registered |

## 8. Clean up

Finish your evidence and recording first. This deletes everything the project created:

```bash
bash scripts/cleanup.sh isp-churn-mlops
```
