# Internet customer churn: from trained model to safe retention call

A SageMaker model flags internet customers who are likely to leave. For those customers only, a Bedrock foundation model turns the support notes into a short brief for the retention agent. If anything fails, the agent still gets the customer, with fixed wording in place of generated text.

![Architecture](docs/architecture.svg)

| Read this | For |
|---|---|
| [Decision note](docs/decision-note.md) | Why it is built this way, release criteria, safety controls, rollback |
| [AWS runbook](docs/aws-runbook.md) | Deploying, evidence to capture, demo script, cleanup |
| [Contributions](CONTRIBUTIONS.md) | What came from the workshop and what is new |
| [Proposal](docs/proposal.md) | The one-paragraph use case |

## Status

The full release path ran on AWS on 31 December 2026: pipeline, manual approval, GitHub Actions deployment, authenticated inference and the retention API. The AWS resources have since been deleted to stop costs, so the evidence below is saved output.

**One gap:** the foundation model integration was deployed and called Bedrock, but the new AWS account never got a successful model reply. Every live at-risk request returned the safe fallback brief instead.

## Run it locally (no AWS account, no cost)

Needs Python 3.13 and a Linux or macOS shell. **On Windows, use WSL** for every command in this README and the runbook. Git Bash and PowerShell are not supported: `python3` may open the Microsoft Store, and the deployment tests need a Linux shell.

**Set up with [uv](https://docs.astral.sh/uv/)**, which downloads Python 3.13 if needed and installs the exact versions in `uv.lock`:

```bash
uv sync
source .venv/bin/activate
```

If uv reports `invalid peer certificate: UnknownIssuer` (a proxy or antivirus is inspecting TLS), run `export UV_NATIVE_TLS=true` and try again. For the Docker builds in `scripts/smoke-containers.sh` and `scripts/deploy.sh`, also run `export PROJECT_CA_BUNDLE=/etc/ssl/certs/ca-certificates.crt` (the Ubuntu path; the bundle must include the proxy's certificate).

Add packages with `uv add <package>` (`--dev` for development tools). The Docker image and CI install from the same `uv.lock`.

**Then run:**

```bash
bash scripts/package-model.sh churn-v1                        # passes the gate
bash scripts/package-model.sh churn-broken --shuffle-labels   # rejected, exit code 1
python scripts/demo_local.py                                  # every success and failure path
pytest -q
```

`demo_local.py` uses the real model, masking, checks and fallbacks. Its two Bedrock calls are canned stand-ins, so it is not evidence of a live Bedrock call. Use the [AWS runbook](docs/aws-runbook.md) for that.

## Where each requirement is met

| Criterion | Code | Evidence |
|---|---|---|
| Automated ML pipeline | `scripts/pipeline-definition.py`, `infra/pipeline.yaml` | [All four steps succeeded](docs/evidence/aws/01-pipeline-steps.txt) |
| Evaluation gate and failure test | `config/gate.json`, `ml/gate.py` | [pass](docs/evidence/local/gate-pass.txt), [reject](docs/evidence/local/gate-reject.txt), [cloud scores](docs/evidence/aws/02b-cloud-evaluation.txt) |
| Registry, versions, approval | `RegisterCandidate` step, `infra/registry.yaml` | [Before approval](docs/evidence/aws/02a-model-before-approval.txt), [after](docs/evidence/aws/02c-model-after-approval.txt) |
| Separate deployment workflow | `.github/workflows/deploy-approved.yml`, `scripts/deploy-approved.sh` | [Workflow run](https://github.com/AJPraneeth/isp-churn-mlops/actions/runs/52987397685), [log extract](docs/evidence/aws/10-github-deployment.txt) |
| Authenticated inference | `scripts/call_api.py endpoint` | [403 unsigned, 200 signed](docs/evidence/aws/04-endpoint-auth.txt) |
| Rollback | [Decision note](docs/decision-note.md#rollback) | Explained, not run live |
| Foundation model integration | `app/workflow.py`, `app/services.py` | Integrated and deployed, but **no successful live model reply**: refused by [Claude Haiku 4.5](docs/evidence/aws/05-brief-bedrock-unavailable.txt) and [Amazon Nova Micro](docs/evidence/aws/11-brief-nova-token-limit.txt) |
| Output validation | `app/brief.py` (`parse`) | `tests/test_app.py`, [simulated malformed output](docs/evidence/aws/07-simulated-malformed_output.txt) |
| PII protection | `app/pii.py`, guardrail in `infra/app.yaml` | [local demo](docs/evidence/local/demo-local.txt), [live log](docs/evidence/aws/09-lambda-log.txt) |
| Output safety | `app/brief.py` (`check_safe`), guardrail | [local demo](docs/evidence/local/demo-local.txt), [live guardrail blocks an injection](docs/evidence/aws/06-brief-injection.txt), [simulated unsafe output](docs/evidence/aws/07-simulated-unsafe_output.txt) |
| Dependency failure handling | `app/workflow.py` | [local demo](docs/evidence/local/demo-local.txt), [real Bedrock access failure](docs/evidence/aws/05-brief-bedrock-unavailable.txt), [real throttling with one retry](docs/evidence/aws/11-brief-nova-token-limit.txt), [simulated scoring outage](docs/evidence/aws/07-simulated-scoring_down.txt) |

Files named `07-simulated-*` come from the live API with one dependency's answer replaced on purpose; the checks and fallbacks are the real ones.

**Foundation model.** The model is a deployment setting, not code. The new account could not use the default, Claude Haiku 5.5. Files 05 to 09 used Claude Haiku 4.5, which AWS refused because the account had no approved use case form. The final deployment used Amazon Nova Micro, which AWS refused with "Too many tokens per day". To deploy with Nova Micro:

```bash
export BEDROCK_PROFILE_PREFIX=us BEDROCK_MODEL_NAME=amazon.nova-micro-v1:0
bash scripts/deploy-app.sh --allow-simulation
```

## Data

`data/generate.py` creates 3,200 training and 800 test customers from a fixed seed. Every customer, name, NIC, phone number and card number in this repository is made up. Because the data is synthetic, the scores show that the release process works. They say nothing about real churn.

## Layout

```
ml/       features, training, evaluation, gate, model server
app/      Lambda workflow: masking, Bedrock calls, validation, fallbacks
infra/    CloudFormation templates
scripts/  package, deploy, call, collect evidence, clean up
config/   release gate, read by both the local test and the cloud pipeline
```
