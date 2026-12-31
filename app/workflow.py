"""Score a customer, then prepare a safe retention brief if they are at risk.

The one rule behind every branch: a failure may cost the agent a generated
brief, but it never exposes personal data, shows unchecked text, or hides an
at-risk customer.
"""

import time

import brief as briefs
import features as contract
import pii
from services import DependencyError

MAX_NOTES_CHARS = 4000
TIME_BUDGET_SECONDS = 24  # API Gateway stops waiting at 30
GENERATION_SECONDS = 15   # one model call (11) plus its output check, worst case (4)
MAX_GENERATIONS = 2


class BadRequest(ValueError):
    """Safe to return to the caller: messages never contain request values."""


def read_request(body):
    if not isinstance(body, dict):
        raise BadRequest("body must be a JSON object")
    customer_id, name, notes = (body.get(k) for k in ("customerId", "customerName", "notes"))
    if not isinstance(customer_id, str) or not 1 <= len(customer_id.strip()) <= 40:
        raise BadRequest("customerId is required")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 120:
        raise BadRequest("customerName is required")
    if not isinstance(notes, str) or len(notes) > MAX_NOTES_CHARS:
        raise BadRequest(f"notes must be text of at most {MAX_NOTES_CHARS} characters")
    try:
        features = contract.validate(body.get("features"))
    except ValueError as error:
        raise BadRequest(str(error)) from None
    # Mask the full name and each part of it, so "Mr Perera" is caught too.
    return features, notes, [customer_id, name, *name.split()]


class RetentionWorkflow:
    def __init__(self, churn_model, guardrail, foundation_model, log=lambda **fields: None, clock=time.monotonic):
        self.churn_model = churn_model
        self.guardrail = guardrail
        self.foundation_model = foundation_model
        self.log = log
        self.clock = clock

    def run(self, body):
        deadline = self.clock() + TIME_BUDGET_SECONDS
        features, notes, known_values = read_request(body)

        try:
            prediction = self.churn_model.predict(features)
        except DependencyError as error:
            self.log(event="scoring_failed", error=str(error))
            return self._result("manual_review", None, None, "none", "scoring_unavailable")

        if not prediction["atRisk"]:
            return self._result("no_action", prediction, None, "none", None)

        try:
            brief = self._generate(features, notes, known_values, prediction, deadline)
            source, reason = "foundation_model", None
        except DependencyError as error:
            self.log(event="brief_failed", error=str(error))
            brief, source, reason = briefs.template(prediction), "template", "foundation_model_unavailable"
        except briefs.InvalidOutput as error:
            self.log(event="brief_invalid", error=str(error))
            brief, source, reason = briefs.template(prediction), "template", "output_failed_validation"
        except briefs.UnsafeOutput as error:
            self.log(event="brief_withheld", error=str(error))
            brief, source, reason = briefs.template(prediction), "template", "blocked_by_safety_check"
        return self._result("call_customer", prediction, brief, source, reason)

    def _generate(self, features, notes, known_values, prediction, deadline):
        # 1. Mask locally, then with the guardrail. If either cannot run, nothing is sent.
        masked, kinds = pii.mask(notes, known_values)
        self.log(event="notes_masked", kinds=kinds)
        if masked.strip():
            status, masked = self.guardrail.apply("INPUT", masked)
            self.log(event="guardrail_input", status=status)
            if status == "BLOCKED":
                raise briefs.UnsafeOutput("input blocked by guardrail")

        offers = briefs.allowed_offers(features)
        message = briefs.user_message(prediction, offers, masked)

        # 2. Generate. Retry once for a transient fault or malformed output, if time allows.
        for attempt in range(1, MAX_GENERATIONS + 1):
            try:
                text = self.foundation_model.generate(briefs.SYSTEM_PROMPT, message)
                brief = briefs.parse(text, offers)
                break
            except (DependencyError, briefs.InvalidOutput) as error:
                self.log(event="generation_attempt_failed", attempt=attempt, error=str(error))
                retryable = getattr(error, "retryable", True)
                time_left = self.clock() + GENERATION_SECONDS <= deadline
                if attempt == MAX_GENERATIONS or not retryable or not time_left:
                    raise

        # 3. Check the text again before anyone sees it. Unsafe output is never retried.
        briefs.check_safe(brief, known_values)
        status, _ = self.guardrail.apply("OUTPUT", briefs.as_text(brief))
        self.log(event="guardrail_output", status=status)
        if status != "NONE":
            raise briefs.UnsafeOutput("output stopped by guardrail")
        return brief

    @staticmethod
    def _result(action, prediction, brief, source, reason):
        return {
            "action": action,
            "prediction": prediction,
            "brief": brief and {**brief, "offer": briefs.OFFERS[brief["offerCode"]]},
            "briefSource": source,
            "degradedReason": reason,
        }
