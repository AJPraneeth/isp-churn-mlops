# Technical decision note

**Architecture.** The model is tabular logistic regression: it trains in seconds, and its coefficients give the risk signals that the brief uses. Building, approving and deploying are separate steps with separate permissions. SageMaker Pipelines builds a candidate (training runs as a Processing job because my new AWS account had no training job quota), a person approves it, and GitHub Actions deploys it using a short-lived OIDC role. The Lambda workflow calls the foundation model only for at-risk customers, which limits cost and data exposure. The model name is a deployment setting, so changing it needs no code change.

**Release criteria.** The gate uses a held-out test split that the training step cannot read.

| Metric | Minimum | Why | churn-v1 |
|---|---|---|---|
| Recall | 0.75 | A missed customer is the costliest error | 0.826 |
| Precision | 0.45 | Limits wasted calls; calling at random would give 0.26 | 0.451 |
| AUC | 0.75 | Catches a poor model hidden by a low threshold | 0.818 |

All three must pass. The broken model shows why: it has 0.90 recall because it flags almost everyone, and it fails the other two. The first design chose its threshold on one validation split and was rejected at 0.41 precision. I kept the minimum and moved to cross-validated threshold selection. The test split has now informed one design change and the precision margin is thin, so a real release would need fresh test data.

**Foundation model controls.**
- *Personal data:* identifiers are never put in the prompt. Notes are masked by local patterns (including Sri Lankan NIC and phone formats), then by a Bedrock guardrail that adds names and addresses. If masking cannot finish, nothing is sent. Logs hold metadata only.
- *Validation:* the output must be one JSON object with exact fields and length limits. Code decides which offers a customer qualifies for, and the model can only pick from those. Invalid output gets one retry.
- *Safety:* personal data, links, and refund or discount promises are blocked locally, then the guardrail checks the text. Unsafe output is never retried or shown.

**Failure handling.** If scoring fails, the case goes to manual review. If Bedrock or the guardrail fails, the agent gets a fixed template and a `degradedReason`; a temporary Bedrock error is retried once. This happened for real: my new account was refused by Claude (access) and Amazon Nova (daily token limit), and the live app returned the template each time. Timeouts and a 24-second budget keep the reply inside the API limit.

## Rollback

*Perform:* run the deployment workflow again with the ARN of the previously approved package. The registry entry pins the exact model archive and image digest, so nothing is rebuilt. *Verify:* the workflow requires a live prediction to return the earlier `modelVersion`; then confirm the endpoint is `InService`. The optional `rollback_demo` drill shows an automatic version: a CloudWatch alarm fires during a blue/green update and SageMaker restores the old fleet.

**Limits.** The data is synthetic. Pattern masking can miss unusual formats. The default `global` profile may process masked text in any AWS Region; the final deployment used the `us` profile.
