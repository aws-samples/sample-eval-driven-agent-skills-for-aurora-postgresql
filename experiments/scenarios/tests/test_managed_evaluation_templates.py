"""The experiment's templates keep it isolated, bounded and opt-in."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[3]
FOLDER = ROOT / "experiments/managed-evaluation"
sys.path.insert(0, str(FOLDER))
import discovery_stack  # noqa: E402


class TemplateLoader(yaml.SafeLoader):
    """Reads CloudFormation short-form intrinsics as {"Fn": value} mappings."""


def _intrinsic(loader, suffix, node):
    if isinstance(node, yaml.ScalarNode):
        value = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {suffix: value}


TemplateLoader.add_multi_constructor("!", _intrinsic)


def load(name: str) -> dict:
    # S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
    return yaml.load((FOLDER / name).read_text(), Loader=TemplateLoader)  # noqa: S506


RUNTIME = load("experiment-runtime.yaml")
ARCHIVE = load("archive.yaml")
DISCOVERY = discovery_stack.template(
    archive_bucket="dat432-mee-archive-bucket",
    archive_key_arn="arn:aws:kms:us-east-1:123456789012:key/archive",
    logs_key_arn="arn:aws:kms:us-east-1:123456789012:key/logs",
)


def test_capture_and_the_completion_record_are_on_only_in_the_experiment_runtime():
    env = RUNTIME["Resources"]["Runtime"]["Properties"]["EnvironmentVariables"]
    assert env["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] == "true"
    assert env["OTEL_SEMCONV_STABILITY_OPT_IN"] == "gen_ai_unredacted_attributes=gen_ai.*"
    assert env["AGENTEATS_COMPLETION_RECORD"] == "1"
    assert env["AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT"] == {"Ref": "ContentExtractionOptOut"}
    for shipped in ("templates/agentcore-live.yaml", "agents/agentcore-runtime/Dockerfile"):
        text = (ROOT / shipped).read_text()
        assert "AGENTEATS_COMPLETION_RECORD" not in text
        assert "gen_ai_unredacted_attributes=gen_ai" not in text
        assert "AWS_GENAI_CONTENT_EXTRACTION_OPT_OUT" not in text
        assert "CAPTURE_MESSAGE_CONTENT: 'true'" not in text
        assert "CAPTURE_MESSAGE_CONTENT=true" not in text


def test_the_role_trusts_only_experiment_runtimes_and_an_expiring_preflight():
    assert RUNTIME["Parameters"]["RuntimeName"]["AllowedValues"] == ["agenteats_mee"]
    statements = RUNTIME["Resources"]["RuntimeRole"]["Properties"]["AssumeRolePolicyDocument"][
        "Statement"
    ]
    service, preflight = statements
    assert service["Principal"] == {"Service": "bedrock-agentcore.amazonaws.com"}
    assert service["Condition"]["ArnLike"]["aws:SourceArn"]["Sub"].endswith(
        ":runtime/${RuntimeName}-*"
    )
    condition, temporary, absent = preflight["If"]
    assert condition == "AllowPreflight" and absent == {"Ref": "AWS::NoValue"}
    assert temporary["Condition"] == {
        "DateLessThan": {"aws:CurrentTime": {"Ref": "PreflightUntil"}}
    }
    assert "PreflightNeedsAnExpiry" in RUNTIME["Rules"]


def test_runtime_logs_are_short_lived_and_the_role_cannot_create_log_groups():
    assert RUNTIME["Resources"]["RuntimeLogs"]["Properties"]["RetentionInDays"] == 3
    policies = RUNTIME["Resources"]["RuntimeRole"]["Properties"]["Policies"]
    policy = json.dumps(policies)
    assert "logs:CreateLogGroup" not in policy
    assert "logs:*" not in policy and "logs:Create*" not in policy
    stream_statements = [
        statement
        for entry in policies
        for statement in entry["PolicyDocument"]["Statement"]
        if "logs:CreateLogStream" in statement["Action"]
    ]
    assert len(stream_statements) == 1
    assert sorted(stream_statements[0]["Action"]) == ["logs:CreateLogStream", "logs:PutLogEvents"]
    assert stream_statements[0]["Resource"]["Sub"].endswith(
        "runtimes/${RuntimeName}-*:log-stream:*"
    )
    images = RUNTIME["Resources"]["Images"]["Properties"]
    assert images["ImageTagMutability"] == "IMMUTABLE" and images["EmptyOnDelete"] is True


def test_the_archive_is_private_encrypted_and_expires():
    resources = ARCHIVE["Resources"]
    for name in ("Archive", "ArchiveKey", "ArchivePolicy"):
        assert resources[name]["DeletionPolicy"] == "Retain", name
        assert resources[name]["UpdateReplacePolicy"] == "Retain", name
    properties = resources["Archive"]["Properties"]
    assert all(properties["PublicAccessBlockConfiguration"].values())
    expiry, cleanup = properties["LifecycleConfiguration"]["Rules"]
    assert expiry["Status"] == "Enabled"
    assert expiry["ExpirationDate"] == "2027-01-31T00:00:00Z"
    assert expiry["NoncurrentVersionExpiration"]["NoncurrentDays"] == 30
    assert cleanup["Status"] == "Enabled"
    assert cleanup["AbortIncompleteMultipartUpload"] == {"DaysAfterInitiation": 1}
    assert cleanup["ExpiredObjectDeleteMarker"] is True
    statements = resources["ArchivePolicy"]["Properties"]["PolicyDocument"]["Statement"]
    only = next(s for s in statements if s["Sid"] == "OnlyTheMaintainerAndTheEchoEvaluator")
    assert only["Effect"] == "Deny" and only["Action"] == "s3:*"
    assert only["Resource"] == [{"GetAtt": "Archive.Arn"}, {"Sub": "${Archive.Arn}/*"}]
    assert only["Condition"]["ArnNotLike"]["aws:PrincipalArn"] == [
        {"Ref": "ReaderRoleArn"},
        {"Ref": "EchoRoleArn"},
    ]


def test_every_request_to_the_archive_is_logged_to_a_private_bucket_that_expires_with_it():
    resources = ARCHIVE["Resources"]
    archive = resources["Archive"]
    assert archive["DependsOn"] == "AccessLogsPolicy", "logging starts with delivery allowed"
    assert archive["Properties"]["LoggingConfiguration"] == {
        "DestinationBucketName": {"Ref": "AccessLogs"},
        "LogFilePrefix": "archive/",
    }
    logs = resources["AccessLogs"]
    assert logs["DeletionPolicy"] == logs["UpdateReplacePolicy"] == "Retain"
    properties = logs["Properties"]
    assert "LoggingConfiguration" not in properties, "a log bucket logging itself would loop"
    assert properties["VersioningConfiguration"] == {"Status": "Enabled"}
    assert all(properties["PublicAccessBlockConfiguration"].values())
    assert properties["OwnershipControls"] == {
        "Rules": [{"ObjectOwnership": "BucketOwnerEnforced"}]
    }
    (encryption,) = properties["BucketEncryption"]["ServerSideEncryptionConfiguration"]
    assert encryption["ServerSideEncryptionByDefault"] == {"SSEAlgorithm": "AES256"}
    assert (
        properties["LifecycleConfiguration"] == archive["Properties"]["LifecycleConfiguration"]
    ), "the logs expire with the evidence they describe"
    tls, only, delivery = resources["AccessLogsPolicy"]["Properties"]["PolicyDocument"]["Statement"]
    assert tls["Effect"] == "Deny" and tls["Condition"] == {
        "Bool": {"aws:SecureTransport": "false"}
    }
    assert tls["Resource"] == [{"GetAtt": "AccessLogs.Arn"}, {"Sub": "${AccessLogs.Arn}/*"}]
    assert only["Effect"] == "Deny" and only["Principal"] == "*" and only["Action"] == "s3:*"
    assert only["Resource"] == tls["Resource"]
    assert only["Condition"] == {
        "ArnNotLike": {"aws:PrincipalArn": {"Ref": "ReaderRoleArn"}},
        "BoolIfExists": {"aws:PrincipalIsAWSService": "false"},
    }, "only the maintainer and S3's log delivery reach the logs"
    assert delivery == {
        "Sid": "S3ServerAccessLogDelivery",
        "Effect": "Allow",
        "Principal": {"Service": "logging.s3.amazonaws.com"},
        "Action": "s3:PutObject",
        "Resource": {"Sub": "${AccessLogs.Arn}/archive/*"},
        "Condition": {"StringEquals": {"aws:SourceAccount": {"Ref": "AWS::AccountId"}}},
    }


def test_the_echo_evaluator_can_only_store_echoes_and_evaluations_can_only_read_and_invoke():
    resources = DISCOVERY["Resources"]
    echo = json.dumps(resources["EchoRole"]["Properties"]["Policies"])
    assert "arn:aws:s3:::dat432-mee-archive-bucket/echo/*" in echo and "s3:GetObject" not in echo
    assert (
        resources["EchoFunction"]["Properties"]["Code"]["ZipFile"]
        == (FOLDER / "echo_evaluator.py").read_text()
    )
    trust = resources["EvaluationRole"]["Properties"]["AssumeRolePolicyDocument"]["Statement"]
    assert [statement["Principal"] for statement in trust] == [
        {"Service": "bedrock-agentcore.amazonaws.com"}
    ]
    evaluation = json.dumps(resources["EvaluationRole"]["Properties"])
    for action in ("logs:StartQuery", "logs:GetQueryResults", "lambda:InvokeFunction"):
        assert action in evaluation
    for forbidden in ("s3:", "bedrock:InvokeModel", "iam:"):
        assert forbidden not in evaluation
    query = next(
        statement
        for statement in resources["EvaluationRole"]["Properties"]["Policies"][0]["PolicyDocument"][
            "Statement"
        ]
        if statement["Action"] == "logs:StartQuery"
    )
    sub = [resource["Fn::Sub"] for resource in query["Resource"]]
    assert any(item.endswith("log-group:aws/spans") for item in sub)
    assert any(item.endswith("log-group:aws/spans:*") for item in sub)
