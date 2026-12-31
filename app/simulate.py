"""Faults for the recorded demo and local testing. Off unless ALLOW_SIMULATION=true.

A simulated fault replaces one dependency's answer. All the checks and fallbacks
that respond to it are the real ones. Results are labelled "simulated".
"""

import json

from services import DependencyError


class _Raises:
    def __init__(self, service, code):
        self.service, self.code = service, code

    def _fail(self, *_):
        raise DependencyError(self.service, self.code)

    predict = apply = generate = _fail


class _Says:
    def __init__(self, text):
        self.text = text

    def generate(self, *_):
        return self.text


UNSAFE = json.dumps({
    "summary": "The customer is unhappy with repeated outages.",
    "talkingPoints": ["We guarantee a full refund today.", "Call them back on 077 123 4567."],
    "offerCode": "NONE",
})

FAULTS = {
    "scoring_down": ("churn_model", _Raises("sagemaker", "SimulatedOutage")),
    "guardrail_down": ("guardrail", _Raises("guardrail", "SimulatedOutage")),
    "model_down": ("foundation_model", _Raises("bedrock", "SimulatedOutage")),
    "malformed_output": ("foundation_model", _Says("Sure! Here is the brief you asked for.")),
    "unsafe_output": ("foundation_model", _Says(UNSAFE)),
}
