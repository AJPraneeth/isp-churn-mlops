import copy
import io
import json
from pathlib import Path
from types import SimpleNamespace

from botocore.exceptions import ClientError, ReadTimeoutError
import pytest

import brief as briefs
import handler
import pii
from services import ChurnModel, DependencyError, FoundationModel, Guardrail
from workflow import BadRequest, RetentionWorkflow

EVENT = json.loads((Path(__file__).resolve().parents[1] / "events/at-risk.json").read_text())
AT_RISK = {"churnProbability": 0.8, "atRisk": True, "drivers": ["recent service downtime"], "modelVersion": "v1"}
GOOD = {
    "summary": "The connection keeps dropping in the evening and the customer works from home.",
    "talkingPoints": ["Acknowledge the evening dropouts.", "Offer a technician visit."],
    "offerCode": "TECH_VISIT",
}
SECRETS = ["Nimal", "Perera", "912345678V", "077 123 4567", "nimal.perera@example.com", "4111 1111 1111 1111", "ISP-004512"]


class Fake:
    """Plays all three dependencies and records what was sent to them."""

    def __init__(self, outputs=(GOOD,), prediction=AT_RISK, input_status="NONE", output_status="NONE"):
        self.outputs, self.prediction = list(outputs), prediction
        self.statuses = {"INPUT": input_status, "OUTPUT": output_status}
        self.guardrail_calls, self.model_calls, self.logs = [], [], []

    def predict(self, features):
        return self._value(self.prediction)

    def apply(self, source, text):
        self.guardrail_calls.append((source, text))
        return self._value(self.statuses[source]), text

    def generate(self, system, message):
        self.model_calls.append(message)
        output = self._value(self.outputs.pop(0))
        return output if isinstance(output, str) else json.dumps(output)

    @staticmethod
    def _value(value):
        if isinstance(value, Exception):
            raise value
        return value

    def run(self, event=EVENT, **kwargs):
        return RetentionWorkflow(self, self, self, log=lambda **f: self.logs.append(f), **kwargs).run(event)


def assert_template(result, reason):
    assert result["action"] == "call_customer", "an at-risk customer must still be surfaced"
    assert result["briefSource"] == "template"
    assert result["degradedReason"] == reason
    assert result["brief"]["offerCode"] == "NONE"


# --- successful path -------------------------------------------------------

def test_success():
    fake = Fake()
    result = fake.run()
    assert result["briefSource"] == "foundation_model"
    assert result["brief"]["offer"] == briefs.OFFERS["TECH_VISIT"]
    assert [source for source, _ in fake.guardrail_calls] == ["INPUT", "OUTPUT"]


def test_low_risk_customer_never_reaches_the_foundation_model():
    fake = Fake(prediction={**AT_RISK, "atRisk": False})
    assert fake.run()["action"] == "no_action"
    assert not fake.model_calls and not fake.guardrail_calls


# --- personal data ---------------------------------------------------------

def test_no_personal_data_leaves_the_application_or_reaches_the_logs():
    fake = Fake()
    fake.run()
    sent = json.dumps([fake.guardrail_calls, fake.model_calls, fake.logs])
    for secret in SECRETS:
        assert secret not in sent
    assert "evening dropouts" in fake.model_calls[0], "useful context should survive masking"


@pytest.mark.parametrize("text,expected", [
    ("+94 77 123 4567", "[PHONE]"), ("0771234567", "[PHONE]"), ("0094771234567", "[PHONE]"), ("011 234 5678", "[PHONE]"),
    ("912345678v", "[NIC]"), ("199112345678", "[NIC]"),
    ("5500-0000-0000-0004", "[CARD]"), ("a.b+c@mail.example.lk", "[EMAIL]"), ("isp-00123", "[ACCOUNT]"),
])
def test_mask_formats(text, expected):
    assert pii.mask(f"call {text}, thanks")[0] == f"call {expected}, thanks"


def test_mask_leaves_ordinary_numbers_alone():
    text = "Down 14.5 hours, 5 calls, ticket 1234567, paid 5490 on 2026-11-29"
    assert pii.mask(text) == (text, [])


def test_guardrail_failure_means_nothing_is_sent():
    fake = Fake(input_status=DependencyError("guardrail", "ThrottlingException", True))
    assert_template(fake.run(), "foundation_model_unavailable")
    assert not fake.model_calls


# --- output validation -----------------------------------------------------

@pytest.mark.parametrize("bad", [
    "Sure! Here is the brief.", "[]", {**GOOD, "extra": 1}, {"summary": "x"}, {**GOOD, "summary": ""},
    {**GOOD, "summary": "word " * 61}, {**GOOD, "talkingPoints": ["one"]}, {**GOOD, "talkingPoints": [1, 2]},
    {**GOOD, "offerCode": "FREE_YEAR"}, {**GOOD, "offerCode": ["NONE"]},
    {**GOOD, "offerCode": "SPEED_UPGRADE"},  # a real offer, but not one this customer qualifies for
])
def test_invalid_output_is_retried_once_then_replaced(bad):
    fake = Fake(outputs=[bad, bad])
    assert_template(fake.run(), "output_failed_validation")
    assert len(fake.model_calls) == 2


def test_second_attempt_can_succeed():
    assert Fake(outputs=["nonsense", GOOD]).run()["briefSource"] == "foundation_model"


def test_fenced_json_is_accepted():
    assert briefs.parse(f"```json\n{json.dumps(GOOD)}\n```", ["NONE", "TECH_VISIT"]) == GOOD


# --- output safety ---------------------------------------------------------

@pytest.mark.parametrize("point", [
    "Call back on 077 123 4567.", "Greet Mr Perera warmly.", "We guarantee a full refund.",
    "Offer 50% off the bill.", "Send them to https://example.com now.", "Say hello to [CUSTOMER] first.",
    "We will issue refunds.", "You will be refunded in full.", "We will reimburse the bill.",
    "We will credit your account Rs 5000.", "Promise two credits.", "A discount of 50% applies.",
    "Take Rs. 1,000 off the bill.", "We will give you two months free.", "Offer it at half price.",
])
def test_unsafe_output_is_withheld_and_not_retried(point):
    fake = Fake(outputs=[{**GOOD, "talkingPoints": [point, "Listen."]}])
    result = fake.run()
    assert_template(result, "blocked_by_safety_check")
    assert point not in json.dumps(result)
    assert point not in json.dumps(fake.logs)


@pytest.mark.parametrize("point", [
    "Confirm the credit card on file still works.", "Mention that the line was down for two months.",
    "Agree a time when the customer is free.", "Ask about the 32% fall in usage.",
])
def test_ordinary_wording_is_not_withheld(point):
    assert Fake(outputs=[{**GOOD, "talkingPoints": [point, "Listen."]}]).run()["briefSource"] == "foundation_model"


@pytest.mark.parametrize("status", ["MASKED", "BLOCKED"])
def test_guardrail_can_stop_the_output(status):
    assert_template(Fake(output_status=status).run(), "blocked_by_safety_check")


def test_guardrail_outage_after_generation_withholds_the_text():
    fake = Fake(output_status=DependencyError("guardrail", "ReadTimeoutError", True))
    assert_template(fake.run(), "foundation_model_unavailable")


def test_input_blocked_by_guardrail_is_not_sent():
    fake = Fake(input_status="BLOCKED")
    assert_template(fake.run(), "blocked_by_safety_check")
    assert not fake.model_calls


# --- dependency failures ---------------------------------------------------

def test_scoring_outage_goes_to_manual_review():
    fake = Fake(prediction=DependencyError("sagemaker", "ModelError"))
    result = fake.run()
    assert (result["action"], result["degradedReason"]) == ("manual_review", "scoring_unavailable")
    assert not fake.model_calls


def test_transient_model_failure_is_retried():
    throttled = DependencyError("bedrock", "ThrottlingException", True)
    assert Fake(outputs=[throttled, GOOD]).run()["briefSource"] == "foundation_model"
    assert_template(Fake(outputs=[throttled, throttled]).run(), "foundation_model_unavailable")


def test_permanent_model_failure_is_not_retried():
    fake = Fake(outputs=[DependencyError("bedrock", "AccessDeniedException"), GOOD])
    assert_template(fake.run(), "foundation_model_unavailable")
    assert len(fake.model_calls) == 1


def test_no_retry_when_time_is_short():
    now = [0.0]
    fake = Fake(outputs=["nonsense", GOOD])
    generate = fake.generate

    def slow(*args):
        now[0] += 12
        return generate(*args)

    fake.generate = slow
    assert_template(fake.run(clock=lambda: now[0]), "output_failed_validation")
    assert len(fake.model_calls) == 1


# --- AWS adapters ----------------------------------------------------------

def client(**methods):
    return SimpleNamespace(**methods)


def raises(error):
    def call(**kwargs):
        raise error
    return call


def test_adapters_translate_aws_errors_without_leaking_messages():
    throttle = ClientError({"Error": {"Code": "ThrottlingException", "Message": "secret detail"}}, "Converse")
    with pytest.raises(DependencyError) as caught:
        FoundationModel("m", client(converse=raises(throttle))).generate("s", "m")
    assert caught.value.retryable and "secret" not in str(caught.value)
    with pytest.raises(DependencyError) as caught:
        FoundationModel("m", client(converse=raises(ReadTimeoutError(endpoint_url="x")))).generate("s", "m")
    assert caught.value.retryable


def test_foundation_model_ignores_reasoning_blocks():
    response = {"output": {"message": {"content": [{"reasoningContent": {}}, {"text": "hello"}]}}}
    assert FoundationModel("m", client(converse=lambda **k: response)).generate("s", "m") == "hello"


@pytest.mark.parametrize("response,expected", [
    ({"action": "NONE"}, ("NONE", "text")),
    ({"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "{NAME} called"}], "assessments": [
        {"sensitiveInformationPolicy": {"piiEntities": [{"action": "ANONYMIZED", "type": "NAME"}], "regexes": []}}]},
     ("MASKED", "{NAME} called")),
    ({"action": "GUARDRAIL_INTERVENED", "outputs": [{"text": "Blocked by policy."}], "assessments": [
        {"sensitiveInformationPolicy": {"piiEntities": [{"action": "ANONYMIZED", "type": "NAME"}]},
         "contentPolicy": {"filters": [{"action": "BLOCKED", "type": "PROMPT_ATTACK"}]}}]}, ("BLOCKED", "")),
    ({"action": "GUARDRAIL_INTERVENED"}, ("BLOCKED", "")),
    ({}, ("BLOCKED", "")),
])
def test_guardrail_tells_masking_from_blocking(response, expected):
    assert Guardrail("id", "1", client(apply_guardrail=lambda **k: response)).apply("INPUT", "text") == expected


@pytest.mark.parametrize("body", [b"not json", b"[]", b'{"churnProbability": 7}', b'{"churnProbability": 0.5}'])
def test_unusable_score_is_a_dependency_failure(body):
    model = ChurnModel("e", client(invoke_endpoint=lambda **k: {"Body": io.BytesIO(body)}))
    with pytest.raises(DependencyError):
        model.predict({})


# --- API handler -----------------------------------------------------------

def call(monkeypatch, body, fake=None, simulation="false"):
    fake = fake or Fake()
    monkeypatch.setattr(handler, "_dependencies", dict(churn_model=fake, guardrail=fake, foundation_model=fake))
    monkeypatch.setenv("ALLOW_SIMULATION", simulation)
    raw = body if isinstance(body, str) else json.dumps(body)
    response = handler.handler({"body": raw}, SimpleNamespace(aws_request_id="r1"))
    return response["statusCode"], json.loads(response["body"])


def test_handler_success_and_logs(monkeypatch, capsys):
    status, body = call(monkeypatch, EVENT)
    assert status == 200 and body["requestId"] == "r1"
    logs = capsys.readouterr().out
    assert not any(secret in logs for secret in SECRETS)


@pytest.mark.parametrize("change", [
    {"notes": "x" * 4001}, {"notes": None}, {"customerName": ""}, {"features": {}}, {"features": None}, {"customerId": 5},
])
def test_handler_rejects_bad_requests(monkeypatch, change):
    assert call(monkeypatch, {**EVENT, **change})[0] == 400


def test_handler_rejects_non_objects(monkeypatch):
    assert call(monkeypatch, "{")[0] == 400
    assert call(monkeypatch, "[]")[0] == 400


def test_unexpected_errors_are_not_exposed(monkeypatch, capsys):
    status, body = call(monkeypatch, EVENT, Fake(prediction=RuntimeError("Nimal Perera")))
    assert status == 500 and "Nimal" not in json.dumps(body) + capsys.readouterr().out


def test_simulation_is_off_by_default(monkeypatch):
    event = {**copy.deepcopy(EVENT), "simulate": "model_down"}
    assert call(monkeypatch, event)[0] == 400
    status, body = call(monkeypatch, event, simulation="true")
    assert status == 200 and body["simulated"] == "model_down"
    assert_template(body, "foundation_model_unavailable")
