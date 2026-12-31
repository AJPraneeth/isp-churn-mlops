"""Thin AWS adapters. Every call is signed with the caller's IAM role."""

import json

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


class DependencyError(Exception):
    """An AWS dependency failed. The message is an error code, never request content."""

    def __init__(self, service, code, retryable=False):
        super().__init__(f"{service}:{code}")
        self.retryable = retryable


RETRYABLE = {
    "ThrottlingException", "ModelTimeoutException", "ServiceUnavailableException",
    "InternalServerException", "ModelNotReadyException",
}


def _client(name, read_timeout):
    # One attempt per call. The workflow owns retries so they stay inside its time budget.
    return boto3.client(name, config=Config(
        connect_timeout=1, read_timeout=read_timeout, retries={"total_max_attempts": 1}))


def _call(service, function, **kwargs):
    try:
        return function(**kwargs)
    except ClientError as error:
        code = error.response.get("Error", {}).get("Code", "ClientError")
        raise DependencyError(service, code, code in RETRYABLE) from None
    except BotoCoreError as error:  # timeouts, connection failures, missing credentials
        name = type(error).__name__
        raise DependencyError(service, name, "Timeout" in name or "Connect" in name) from None


class ChurnModel:
    def __init__(self, endpoint_name, client=None):
        self.endpoint_name = endpoint_name
        self.client = client or _client("sagemaker-runtime", 3)

    def predict(self, features):
        response = _call("sagemaker", self.client.invoke_endpoint, EndpointName=self.endpoint_name,
                         ContentType="application/json", Body=json.dumps(features))
        try:
            result = json.loads(response["Body"].read())
            probability = result["churnProbability"]
            valid = (
                isinstance(probability, (int, float)) and not isinstance(probability, bool)
                and 0 <= probability <= 1
                and isinstance(result["atRisk"], bool)
                and isinstance(result["modelVersion"], str)
                and isinstance(result["drivers"], list)
                and all(isinstance(d, str) for d in result["drivers"])
            )
        except (ValueError, KeyError, TypeError, BotoCoreError):
            valid = False
        if not valid:
            raise DependencyError("sagemaker", "InvalidResponse")
        return result


class Guardrail:
    """Standalone ApplyGuardrail, so masking and blocking can be told apart."""

    def __init__(self, guardrail_id, version, client=None):
        self.id, self.version = guardrail_id, version
        self.client = client or _client("bedrock-runtime", 3)

    def apply(self, source, text):
        """Return ("NONE" | "MASKED" | "BLOCKED", text)."""
        response = _call("guardrail", self.client.apply_guardrail, guardrailIdentifier=self.id,
                         guardrailVersion=self.version, source=source,
                         content=[{"text": {"text": text}}])
        if response.get("action") == "NONE":
            return "NONE", text
        actions = _actions(response.get("assessments", []))
        outputs = response.get("outputs") or []
        # Anything other than pure masking counts as blocked, including unknown actions.
        if actions == {"ANONYMIZED"} and outputs:
            return "MASKED", outputs[0]["text"]
        return "BLOCKED", ""


def _actions(node):
    """Collect every policy action in the assessments, ignoring ones that did nothing."""
    if isinstance(node, list):
        return set().union(*map(_actions, node))
    if not isinstance(node, dict):
        return set()
    own = {node["action"]} if isinstance(node.get("action"), str) else set()
    return (own - {"NONE"}).union(*map(_actions, node.values()))


class FoundationModel:
    def __init__(self, model_id, client=None):
        self.model_id = model_id
        self.client = client or _client("bedrock-runtime", 10)

    def generate(self, system, message):
        request = {
            "modelId": self.model_id,
            "system": [{"text": system}],
            "messages": [{"role": "user", "content": [{"text": message}]}],
            "inferenceConfig": {"maxTokens": 600},
        }
        if "anthropic." in self.model_id:
            # A short, fixed-format brief does not need extended thinking.
            request["additionalModelRequestFields"] = {"thinking": {"type": "disabled"}}
        response = _call("bedrock", self.client.converse, **request)
        blocks = response.get("output", {}).get("message", {}).get("content", [])
        return "".join(b["text"] for b in blocks if isinstance(b.get("text"), str))
