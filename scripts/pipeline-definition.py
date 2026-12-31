"""Emit the SageMaker Pipelines definition for one release.

Adapted from the workshop. Changed here: the gate checks every metric in
config/gate.json, and the test split goes only to the evaluation step.
Training runs as a Processing job instead of a training job.
"""

import json
from pathlib import Path
import sys

GATE = json.loads((Path(__file__).resolve().parents[1] / "config/gate.json").read_text())["metrics"]


(
    bucket, train_uri, test_uri, training_image, serving_image, job_role,
    package_group, version, training_type, evaluation_type, serving_type,
) = sys.argv[1:]

# Reading the location from the step also makes the later steps wait for training.
model_uri = {
    "Std:Join": {
        "On": "/",
        "Values": [
            {"Get": "Steps.TrainModel.ProcessingOutputConfig.Outputs['model'].S3Output.S3Uri"},
            "model.tar.gz",
        ],
    }
}
report_prefix = {
    "Std:Join": {
        "On": "/",
        "Values": [f"s3://{bucket}/evaluation-output", {"Get": "Execution.PipelineExecutionId"}],
    }
}
report_uri = {
    "Std:Join": {
        "On": "/",
        "Values": [*report_prefix["Std:Join"]["Values"], "evaluation.json"],
    }
}

def processing_input(name, uri):
    return {
        "InputName": name,
        "S3Input": {
            "S3Uri": uri,
            "LocalPath": f"/opt/ml/processing/{name}",
            "S3DataType": "S3Prefix",
            "S3InputMode": "File",
            "S3DataDistributionType": "FullyReplicated",
        },
    }


# Training runs as a Processing job because new AWS accounts often have no training job quota.
# The code and image are the same ones a training job would use.
training = {
    "Name": "TrainModel",
    "Type": "Processing",
    "Arguments": {
        "RoleArn": job_role,
        "AppSpecification": {
            "ImageUri": training_image,
            "ContainerEntrypoint": ["bash", "-c", (
                "mkdir -p /tmp/model && python /opt/program/train.py"
                " && tar -czf /opt/ml/processing/model/model.tar.gz -C /tmp/model model.joblib metadata.json"
            )],
        },
        "Environment": {
            "PROJECT_MODEL_VERSION": version,
            "PROJECT_DATA_DIR": "/opt/ml/processing/train",
            "PROJECT_MODEL_DIR": "/tmp/model",
        },
        "ProcessingInputs": [processing_input("train", train_uri)],
        "ProcessingResources": {
            "ClusterConfig": {"InstanceCount": 1, "InstanceType": training_type, "VolumeSizeInGB": 10}
        },
        "ProcessingOutputConfig": {"Outputs": [{
            "OutputName": "model",
            "S3Output": {
                "S3Uri": {"Std:Join": {
                    "On": "/",
                    "Values": [f"s3://{bucket}/training-output", {"Get": "Execution.PipelineExecutionId"}],
                }},
                "LocalPath": "/opt/ml/processing/model",
                "S3UploadMode": "EndOfJob",
            },
        }]},
        "NetworkConfig": {"EnableNetworkIsolation": True},
        "StoppingCondition": {"MaxRuntimeInSeconds": 900},
    },
}


evaluation = {
    "Name": "EvaluateModel",
    "Type": "Processing",
    "PropertyFiles": [{
        "PropertyFileName": "EvaluationReport",
        "OutputName": "evaluation",
        "FilePath": "evaluation.json",
    }],
    "Arguments": {
        "RoleArn": job_role,
        "AppSpecification": {
            "ImageUri": training_image,
            "ContainerEntrypoint": ["python", "/opt/program/evaluate.py"],
            "ContainerArguments": [
                "--model", "/opt/ml/processing/model/model.tar.gz",
                "--data", "/opt/ml/processing/data/test.csv",
                "--report", "/opt/ml/processing/evaluation/evaluation.json",
            ],
        },
        "ProcessingInputs": [processing_input("model", model_uri), processing_input("data", test_uri)],
        "ProcessingResources": {
            "ClusterConfig": {"InstanceCount": 1, "InstanceType": evaluation_type, "VolumeSizeInGB": 10}
        },
        "ProcessingOutputConfig": {"Outputs": [{
            "OutputName": "evaluation",
            "S3Output": {
                "S3Uri": report_prefix,
                "LocalPath": "/opt/ml/processing/evaluation",
                "S3UploadMode": "EndOfJob",
            },
        }]},
        "NetworkConfig": {"EnableNetworkIsolation": True},
        "StoppingCondition": {"MaxRuntimeInSeconds": 900},
    },
}
register = {
    "Name": "RegisterCandidate",
    "Type": "RegisterModel",
    "Arguments": {
        "ModelPackageGroupName": package_group,
        "ModelPackageDescription": f"Churn classifier release {version}",
        "ModelApprovalStatus": "PendingManualApproval",
        "SkipModelValidation": "All",
        "CustomerMetadataProperties": {"ReleaseVersion": version},
        "InferenceSpecification": {
            "Containers": [{"Image": serving_image, "ModelDataUrl": model_uri}],
            "SupportedContentTypes": ["application/json"],
            "SupportedResponseMIMETypes": ["application/json"],
            "SupportedRealtimeInferenceInstanceTypes": [serving_type],
        },
        "ModelMetrics": {"ModelQuality": {
            "Statistics": {"ContentType": "application/json", "S3Uri": report_uri},
        }},
    },
}
gate = {
    "Name": "CheckReleaseGate",
    "Type": "Condition",
    "Arguments": {
        "Conditions": [{
            "Type": "GreaterThanOrEqualTo",
            "LeftValue": {"Std:JsonGet": {
                "PropertyFile": {"Get": "Steps.EvaluateModel.PropertyFiles.EvaluationReport"},
                "Path": f"binary_classification_metrics.{metric}.value",
            }},
            "RightValue": {"Get": f"Parameters.{rule['parameter']}"},
        } for metric, rule in GATE.items()],
        "IfSteps": [register],
        "ElseSteps": [{
            "Name": "RejectBelowThreshold",
            "Type": "Fail",
            "Arguments": {"ErrorMessage": "The model did not meet every minimum in the release gate."},
        }],
    },
}

print(json.dumps({
    "Version": "2020-12-01",
    "Parameters": [{
        "Name": rule["parameter"], "Type": "Float", "DefaultValue": rule["minimum"],
    } for rule in GATE.values()],
    "Steps": [training, evaluation, gate],
}, indent=2))
