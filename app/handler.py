"""Lambda entry point behind an IAM-authenticated API Gateway route."""

import base64
import json
import os

from services import ChurnModel, FoundationModel, Guardrail
from simulate import FAULTS
from workflow import BadRequest, RetentionWorkflow

_dependencies = None


def dependencies():
    global _dependencies
    if _dependencies is None:
        _dependencies = {
            "churn_model": ChurnModel(os.environ["CHURN_ENDPOINT"]),
            "guardrail": Guardrail(os.environ["GUARDRAIL_ID"], os.environ["GUARDRAIL_VERSION"]),
            "foundation_model": FoundationModel(os.environ["BEDROCK_MODEL_ID"]),
        }
    return _dependencies


def respond(status, body):
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body),
    }


def handler(event, context):
    request_id = context.aws_request_id

    def log(**fields):
        # Metadata only. Notes, names, prompts and generated text are never logged.
        print(json.dumps({"requestId": request_id, **fields}))

    try:
        raw = event.get("body") or ""
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw)
        body = json.loads(raw)
    except (ValueError, RecursionError):
        return respond(400, {"error": "body must be valid JSON", "requestId": request_id})

    try:
        parts = dict(dependencies())
        fault = body.get("simulate") if isinstance(body, dict) else None
        if fault is not None:
            if os.getenv("ALLOW_SIMULATION") != "true" or not isinstance(fault, str) or fault not in FAULTS:
                raise BadRequest("simulate is not available")
            name, replacement = FAULTS[fault]
            parts[name] = replacement
        result = RetentionWorkflow(**parts, log=log).run(body)
    except BadRequest as error:
        return respond(400, {"error": str(error), "requestId": request_id})
    except Exception as error:  # last resort: log the type, tell the caller nothing internal
        log(event="unexpected_error", error=type(error).__name__)
        return respond(500, {"error": "internal error", "requestId": request_id})

    if fault:
        result["simulated"] = fault
    log(event="completed", action=result["action"], briefSource=result["briefSource"],
        degradedReason=result["degradedReason"],
        modelVersion=(result["prediction"] or {}).get("modelVersion"), simulated=fault)
    return respond(200, {"requestId": request_id, **result})
