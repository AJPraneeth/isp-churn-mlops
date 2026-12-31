"""Serve the churn model using SageMaker's HTTP contract (/ping, /invocations).

HTTP handling is adapted from the workshop server. The model contract, risk
drivers and validation are specific to this project.
"""

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path

import joblib

from features import COLUMN_LABELS, COLUMNS, to_vector, validate

MAX_REQUEST_BYTES = 16_384


def predict(model, metadata, row):
    vector = [to_vector(validate(row))]
    probability = float(model.predict_proba(vector)[0, 1])
    # In a linear model, coefficient x scaled value is each input's push on the score.
    scaler, classifier = model[0], model[-1]
    pushes = scaler.transform(vector)[0] * classifier.coef_[0]
    ranked = sorted(zip(pushes, COLUMNS), reverse=True)
    # A contract column can push upwards only by being absent, so it is not a driver.
    drivers = [COLUMN_LABELS[c] for push, c in ranked if push > 0.05 and "=" not in c][:3]
    return {
        "churnProbability": round(probability, 4),
        "atRisk": probability >= metadata["threshold"],
        "drivers": drivers,
        "modelVersion": metadata["modelVersion"],
    }


class InferenceHandler(BaseHTTPRequestHandler):
    def respond(self, status, result):
        body = json.dumps(result).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        ok = self.path == "/ping"
        self.respond(200 if ok else 404, {"status": "ok"} if ok else {"error": "unknown route"})

    def do_POST(self):
        if self.path != "/invocations":
            return self.respond(404, {"error": "unknown route"})
        if self.headers.get_content_type() != "application/json":
            return self.respond(415, {"error": "Content-Type must be application/json"})
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 0 < size <= MAX_REQUEST_BYTES:
            return self.respond(400, {"error": "invalid body length"})
        self.connection.settimeout(5)
        try:
            row = json.loads(self.rfile.read(size))
        except TimeoutError:
            return self.respond(408, {"error": "request body timed out"})
        except (ValueError, RecursionError):
            return self.respond(400, {"error": "body must be valid JSON"})
        try:
            result = predict(self.server.model, self.server.metadata, row)
        except ValueError as error:
            return self.respond(400, {"error": str(error)})
        self.respond(200, result)

    def log_request(self, code="-", size="-"):
        print(json.dumps({"status": int(code), "method": self.command}))


def build_server(model_dir, bind="0.0.0.0", port=8080):
    # joblib can run code on load: the artifact must come from the access-controlled bucket.
    server = ThreadingHTTPServer((bind, port), InferenceHandler)
    server.model = joblib.load(Path(model_dir) / "model.joblib")
    server.metadata = json.loads((Path(model_dir) / "metadata.json").read_text())
    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["serve"])
    parser.add_argument("--bind", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8080)
    parser.add_argument("--model-dir", default=os.getenv("MODEL_DIR", "/opt/ml/model"))
    args = parser.parse_args()
    with build_server(args.model_dir, args.bind, args.port) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
