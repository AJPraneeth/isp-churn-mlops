"""The deployment script must refuse a package that nobody approved."""

import os
from pathlib import Path
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
ARN = "arn:aws:sagemaker:us-east-1:123456789012:model-package/isp-churn-mlops-registry/{}"
FAKE_AWS = """#!/usr/bin/env bash
echo "$*" >> "$AWS_CALLS"
case "$1 $2" in
  "sts get-caller-identity") echo 123456789012 ;;
  "sagemaker describe-model-package") printf '%s\\tCompleted\\timg\\turi\\tv1\\tml.t2.medium\\n' "$APPROVAL" ;;
  *) echo None ;;
esac
"""


def deploy(tmp_path, arn, approval):
    fake = tmp_path / "aws"
    fake.write_text(FAKE_AWS)
    fake.chmod(0o755)
    env = {**os.environ, "PATH": f"{tmp_path}:{os.environ['PATH']}", "AWS_REGION": "us-east-1",
           "PROJECT_ACCOUNT_ID": "123456789012", "AWS_CALLS": str(tmp_path / "calls"), "APPROVAL": approval}
    env.pop("PROJECT_STACK", None)
    result = subprocess.run(["bash", ROOT / "scripts/deploy-approved.sh", arn], env=env, capture_output=True, text=True)
    return result, (tmp_path / "calls").read_text()


@pytest.mark.parametrize("approval", ["PendingManualApproval", "Rejected"])
def test_unapproved_package_is_blocked(tmp_path, approval):
    result, calls = deploy(tmp_path, ARN.format(1), approval)
    assert result.returncode == 3 and approval in result.stderr
    assert "cloudformation deploy" not in calls


def test_package_from_another_group_is_blocked(tmp_path):
    result, calls = deploy(tmp_path, ARN.format(1).replace("isp-churn-mlops", "other"), "Approved")
    assert result.returncode == 2
    assert "describe-model-package" not in calls


def test_approved_package_with_unknown_assets_is_blocked(tmp_path):
    result, calls = deploy(tmp_path, ARN.format(1), "Approved")
    assert result.returncode == 2
    assert "cloudformation deploy" not in calls
