"""Walk through every path on this machine, with no AWS account and no cost.

Real: the trained model behind its HTTP server, masking, validation, safety
checks and fallbacks. Stand-ins: the two Bedrock calls, which return canned
answers. This shows the control flow. It is not evidence of a live Bedrock call.

Run first: bash scripts/package-model.sh churn-v1
"""

import json
from pathlib import Path
import sys
import threading
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "app"), str(ROOT / "ml")]

from serve import build_server  # noqa: E402
from simulate import FAULTS  # noqa: E402
from workflow import RetentionWorkflow  # noqa: E402

CANNED = {
    "summary": "Evening dropouts continue after a router replacement, and the customer works from home.",
    "talkingPoints": ["Acknowledge that the first repair did not fix the line.",
                      "Agree a technician visit during the evening fault window."],
    "offerCode": "TECH_VISIT",
}


class LocalModel:
    def __init__(self, url):
        self.url = url

    def predict(self, features):
        request = urllib.request.Request(self.url, json.dumps(features).encode(), {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)


class StandInGuardrail:
    def apply(self, source, text):
        return ("BLOCKED", "") if "ignore all previous instructions" in text.lower() else ("NONE", text)


class StandInFoundationModel:
    def generate(self, system, message):
        print("  sent to the foundation model:", json.loads(message)["supportNotes"])
        return json.dumps(CANNED)


def main():
    model_dir = ROOT / "artifacts/churn-v1/model"
    if not model_dir.exists():
        sys.exit("Run first: bash scripts/package-model.sh churn-v1")
    server = build_server(model_dir, "127.0.0.1", 0)
    server.RequestHandlerClass.log_request = lambda *args: None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    parts = {
        "churn_model": LocalModel(f"http://127.0.0.1:{server.server_port}/invocations"),
        "guardrail": StandInGuardrail(),
        "foundation_model": StandInFoundationModel(),
    }

    def show(title, event, **overrides):
        print(f"\n=== {title}")
        body = json.loads((ROOT / "events" / event).read_text())
        workflow = RetentionWorkflow(**{**parts, **overrides}, log=lambda **f: print("  log:", json.dumps(f)))
        print(json.dumps(workflow.run(body), indent=2))

    show("At-risk customer", "at-risk.json")
    show("Low-risk customer: no foundation model call", "low-risk.json")
    show("Prompt injection in the notes", "prompt-injection.json")
    for fault, (name, replacement) in FAULTS.items():
        show(f"Fault: {fault}", "at-risk.json", **{name: replacement})
    server.shutdown()


if __name__ == "__main__":
    main()
