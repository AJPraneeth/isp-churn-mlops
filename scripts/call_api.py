"""Call the deployed system with and without credentials.

python scripts/call_api.py endpoint                      SageMaker endpoint: unsigned, then signed
python scripts/call_api.py brief events/at-risk.json     Brief API: unsigned, then signed
python scripts/call_api.py brief events/at-risk.json --simulate model_down
"""

import argparse
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest


def post(url, body, headers):
    request = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=35) as response:
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:
        return error.code, error.read().decode()


def signed_headers(session, service, url, body):
    request = AWSRequest("POST", url, data=body, headers={"Content-Type": "application/json"})
    SigV4Auth(session.get_credentials().get_frozen_credentials(), service, session.region_name).add_auth(request)
    return dict(request.headers)


def show(title, status, body):
    print(f"\n== {title}: HTTP {status}")
    try:
        print(json.dumps(json.loads(body), indent=2))
    except ValueError:
        print(body)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("target", choices=["endpoint", "brief"])
    parser.add_argument("event", type=Path, nargs="?")
    parser.add_argument("--simulate")
    args = parser.parse_args()

    session = boto3.Session(region_name=os.environ["AWS_REGION"])
    stack = os.getenv("PROJECT_STACK", "isp-churn-mlops")
    event = args.event or Path("events/features.json" if args.target == "endpoint" else "events/at-risk.json")
    payload = json.loads(event.read_text())
    if args.simulate:
        payload["simulate"] = args.simulate
    body = json.dumps(payload).encode()

    if args.target == "endpoint":
        service = "sagemaker"
        url = f"https://runtime.sagemaker.{session.region_name}.amazonaws.com/endpoints/{stack}/invocations"
    else:
        service = "execute-api"
        outputs = session.client("cloudformation").describe_stacks(StackName=f"{stack}-app")["Stacks"][0]["Outputs"]
        url = next(o["OutputValue"] for o in outputs if o["OutputKey"] == "BriefUrl")

    unsigned, text = post(url, body, {"Content-Type": "application/json"})
    show("Without credentials (must be refused)", unsigned, text)
    signed, text = post(url, body, signed_headers(session, service, url, body))
    show("Signed with IAM credentials", signed, text)
    sys.exit(0 if unsigned == 403 and signed == 200 else 1)


if __name__ == "__main__":
    main()
