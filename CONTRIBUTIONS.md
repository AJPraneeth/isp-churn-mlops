# Reused code and contributions

## Reused from the workshop

Source: [sagemaker-ai-signal-to-action-workshop](https://github.com/rav94/sagemaker-ai-signal-to-action-workshop) by Ravindu Fernando, MIT License ([copy](LICENSE-WORKSHOP)).

| File | Change made here |
|---|---|
| `infra/bootstrap.yaml`, `registry.yaml`, `studio.yaml`, `pipeline.yaml`, `serving.yaml`, `github-deploy-iam.yaml` | Renamed for this project |
| `scripts/deploy.sh`, `deploy-approved.sh`, `setup-github-iam.sh` | Renamed; separate train and test uploads; new test request |
| `.github/workflows/deploy-approved.yml` | Renamed |
| `scripts/pipeline-definition.py` | Gate reads three metrics from `config/gate.json`; training cannot see the test split; training runs as a Processing job |
| `ml/serve.py`, `scripts/smoke-containers.sh`, `Dockerfile` | HTTP and test structure kept; model contract is new |

The Bedrock workshop repository was read for ideas (validate, retry once, guardrail). Its code was not copied.

## New in this project

- Churn use case, synthetic data generator, features, training and evaluation
- Three-metric release gate shared by the cloud pipeline and the local failure test
- Retention workflow: masking, guardrail handling, output validation, safety checks, fallbacks, time budget
- `infra/app.yaml`: guardrail, Lambda and IAM-authenticated API
- Tests, evidence collection, authenticated-call script, cleanup script

## AI assistance

An AI assistant (Claude) helped write the code and documentation. **Before submitting, replace this line with what you reviewed, changed and ran yourself, in the form your university requires.**
