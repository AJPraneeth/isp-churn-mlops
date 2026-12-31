import json
from pathlib import Path
import subprocess
import sys
import threading
import urllib.error
import urllib.request

import pytest

import features
import gate
import serve

ROOT = Path(__file__).resolve().parents[1]
GOOD = json.loads((ROOT / "events/features.json").read_text())


def package(folder, *flags):
    """Run the same train and evaluate commands the pipeline runs."""
    subprocess.run([sys.executable, ROOT / "ml/train.py", "--version", "test-v1", "--model-dir", folder, *flags],
                   check=True, capture_output=True)
    subprocess.run(["tar", "-czf", folder / "model.tar.gz", "-C", folder, "model.joblib", "metadata.json"], check=True)
    subprocess.run([sys.executable, ROOT / "ml/evaluate.py", "--model", folder / "model.tar.gz",
                    "--data", ROOT / "data/test.csv", "--report", folder / "evaluation.json"],
                   check=True, capture_output=True)
    return folder


@pytest.fixture(scope="module")
def good_model(tmp_path_factory):
    return package(tmp_path_factory.mktemp("good"))


@pytest.fixture(scope="module")
def broken_model(tmp_path_factory):
    return package(tmp_path_factory.mktemp("broken"), "--shuffle-labels")


def run_gate(folder):
    return subprocess.run([sys.executable, ROOT / "ml/gate.py", folder / "evaluation.json"],
                          capture_output=True, text=True)


def test_gate_accepts_the_real_model(good_model):
    result = run_gate(good_model)
    assert result.returncode == 0, result.stdout


def test_gate_rejects_a_model_trained_on_shuffled_labels(broken_model):
    result = run_gate(broken_model)
    assert result.returncode == 1
    assert "REJECTED" in result.stdout


@pytest.mark.parametrize("metric", ["recall", "precision", "auc"])
def test_every_metric_can_fail_the_gate_alone(metric):
    rules = json.loads(gate.GATE.read_text())
    values = {name: {"value": rule["minimum"]} for name, rule in rules["metrics"].items()}
    assert all(row[3] for row in gate.check({"binary_classification_metrics": values}, rules))
    values[metric] = {"value": rules["metrics"][metric]["minimum"] - 0.001}
    failed = [row[0] for row in gate.check({"binary_classification_metrics": values}, rules) if not row[3]]
    assert failed == [metric]


def test_cloud_pipeline_uses_the_same_gate():
    args = ["bucket", "s3://b/train.csv", "s3://b/test.csv", "train-img", "serve-img", "role", "group", "v1", "a", "b", "c"]
    out = subprocess.run([sys.executable, ROOT / "scripts/pipeline-definition.py", *args],
                         check=True, capture_output=True, text=True).stdout
    definition = json.loads(out)
    training, evaluation, condition = definition["Steps"]
    minimums = {p["Name"]: p["DefaultValue"] for p in definition["Parameters"]}
    rules = json.loads(gate.GATE.read_text())["metrics"]
    checked = {
        c["LeftValue"]["Std:JsonGet"]["Path"].split(".")[1]: minimums[c["RightValue"]["Get"].split(".")[1]]
        for c in condition["Arguments"]["Conditions"]
    }
    assert checked == {name: rule["minimum"] for name, rule in rules.items()}
    assert [s["Type"] for s in condition["Arguments"]["IfSteps"]] == ["RegisterModel"]
    assert [s["Type"] for s in condition["Arguments"]["ElseSteps"]] == ["Fail"]
    assert condition["Arguments"]["IfSteps"][0]["Arguments"]["ModelApprovalStatus"] == "PendingManualApproval"
    assert "test.csv" not in json.dumps(training), "the training step must not see the test split"


def test_registered_model_is_the_one_that_was_trained_and_evaluated():
    args = ["bucket", "s3://b/train.csv", "s3://b/test.csv", "train-img", "serve-img", "role", "group", "v1", "a", "b", "c"]
    out = subprocess.run([sys.executable, ROOT / "scripts/pipeline-definition.py", *args],
                         check=True, capture_output=True, text=True).stdout
    training, evaluation, condition = json.loads(out)["Steps"]
    output = training["Arguments"]["ProcessingOutputConfig"]["Outputs"][0]
    # deploy-approved.sh accepts only s3://BUCKET/training-output/*/model.tar.gz
    assert output["S3Output"]["S3Uri"]["Std:Join"]["Values"][0] == "s3://bucket/training-output"
    registered = condition["Arguments"]["IfSteps"][0]["Arguments"]["InferenceSpecification"]["Containers"][0]["ModelDataUrl"]
    evaluated = evaluation["Arguments"]["ProcessingInputs"][0]["S3Input"]["S3Uri"]
    assert registered == evaluated
    assert registered["Std:Join"]["Values"] == [
        {"Get": f"Steps.TrainModel.ProcessingOutputConfig.Outputs['{output['OutputName']}'].S3Output.S3Uri"}, "model.tar.gz"]


@pytest.mark.parametrize("change", [
    {"tenure_months": -1}, {"tenure_months": 2.5}, {"tenure_months": True}, {"tenure_months": "5"},
    {"usage_change_pct": float("nan")}, {"tenure_months": float("inf")}, {"contract": "forever"}, {"extra": 1},
])
def test_bad_features_are_rejected(change):
    with pytest.raises(ValueError):
        features.validate({**GOOD, **change})


def test_http_contract(good_model):
    server = serve.build_server(good_model, "127.0.0.1", 0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{server.server_port}/invocations"

    def post(body):
        request = urllib.request.Request(url, json.dumps(body).encode(), {"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    try:
        status, result = post(GOOD)
        assert status == 200
        assert result["modelVersion"] == "test-v1"
        assert result["atRisk"] is True
        assert result["drivers"]
        assert post({"tenure_months": 1})[0] == 400
        assert post([])[0] == 400
    finally:
        server.shutdown()
        server.server_close()
