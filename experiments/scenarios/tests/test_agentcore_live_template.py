"""The dev Runtime role reaches data only through the Gateway, and can report its traces."""

import fnmatch
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[3]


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
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "templates/agentcore-live.yaml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)
RESOURCES = TEMPLATE["Resources"]


#: Resource types that attach a policy document to a role from outside the role.
ATTACHED_POLICY_TYPES = ("AWS::IAM::Policy", "AWS::IAM::RolePolicy", "AWS::IAM::ManagedPolicy")


def refers_to(value, logical_id):
    """Whether a template value names a resource by Ref, GetAtt or a Sub placeholder."""
    if isinstance(value, list):
        return any(refers_to(item, logical_id) for item in value)
    if isinstance(value, str):
        return f"${{{logical_id}}}" in value or f"${{{logical_id}." in value
    if not isinstance(value, dict):
        return False
    target = value.get("Ref") or value.get("GetAtt") or value.get("Fn::GetAtt")
    if isinstance(target, list):
        target = ".".join(str(part) for part in target)
    if target == logical_id or str(target).startswith(f"{logical_id}."):
        return True
    return refers_to(list(value.values()), logical_id)


def role_policy_documents(resources, role):
    """Every policy document the template gives a role, and the managed policies it cannot read.

    Args:
        resources: The template's ``Resources``.
        role: The role's logical ID.

    Returns:
        ``(documents, opaque)``. ``documents`` holds the role's inline ``Policies`` and
        each ``AWS::IAM::Policy``, ``RolePolicy`` or ``ManagedPolicy`` that names the role
        in ``Roles`` or ``RoleName`` or that the role lists in ``ManagedPolicyArns``.
        ``opaque`` holds the ``ManagedPolicyArns`` entries this template does not define.
    """
    properties = resources[role]["Properties"]
    documents = [policy["PolicyDocument"] for policy in properties.get("Policies", [])]
    listed = properties.get("ManagedPolicyArns", [])
    defined = [name for name in resources if refers_to(listed, name)]
    opaque = [entry for entry in listed if not any(refers_to(entry, name) for name in defined)]
    for name, resource in resources.items():
        attached = resource.get("Properties", {})
        names_role = refers_to([attached.get("Roles"), attached.get("RoleName")], role)
        if resource.get("Type") in ATTACHED_POLICY_TYPES and (names_role or name in defined):
            documents.append(attached["PolicyDocument"])
    return documents, opaque


def statements(documents):
    """Flatten policy documents; a lone ``Statement`` object counts as a one-item list."""
    found = [document["Statement"] for document in documents]
    return [item for entry in found for item in (entry if isinstance(entry, list) else [entry])]


def runtime_statements():
    """Every statement that applies to the Runtime role, inline or attached."""
    return statements(role_policy_documents(RESOURCES, "RuntimeRole")[0])


def actions(statement):
    action = statement["Action"]
    return [action] if isinstance(action, str) else action


#: Actions the Runtime role must not be able to perform, directly or through a wildcard:
#: the agent reaches data and telemetry only through the Gateway.
FORBIDDEN = (
    "rds-data:ExecuteStatement",
    "rds-data:BeginTransaction",
    "secretsmanager:GetSecretValue",
    "rds:DescribeDBInstances",
    "rds:DescribeDBClusters",
    "rds:DescribeDBProxies",
    "pi:GetResourceMetrics",
    "pi:DescribeDimensionKeys",
    "cloudwatch:GetMetricData",
    "cloudwatch:GetMetricStatistics",
    "logs:StartQuery",
    "logs:GetQueryResults",
    "logs:StopQuery",
    "logs:FilterLogEvents",
    "logs:GetLogEvents",
    "lambda:InvokeFunction",
)


def grants(pattern, action):
    """Whether an IAM action pattern (with * and ? wildcards) covers ``action``."""
    return fnmatch.fnmatchcase(action.lower(), pattern.lower())


def test_the_runtime_role_has_no_direct_data_or_telemetry_read_access():
    granted = [action for statement in runtime_statements() for action in actions(statement)]
    covered = [
        (pattern, action) for pattern in granted for action in FORBIDDEN if grants(pattern, action)
    ]

    assert covered == []
    assert all(statement.get("Effect") == "Allow" for statement in runtime_statements())
    assert not [statement for statement in runtime_statements() if "NotAction" in statement]


@pytest.mark.parametrize("pattern", ["*", "logs:*", "cloudwatch:Get*", "rds*:*", "PI:*"])
def test_the_wildcard_check_catches_broad_grants(pattern):
    assert any(grants(pattern, action) for action in FORBIDDEN)


def test_the_runtime_role_invokes_only_the_event_gateway():
    gateway = [s for s in runtime_statements() if "bedrock-agentcore:InvokeGateway" in actions(s)]

    assert len(gateway) == 1
    assert actions(gateway[0]) == ["bedrock-agentcore:InvokeGateway"]
    assert gateway[0]["Resource"] == {"Ref": "GatewayArn"}


def test_the_runtime_role_holds_the_documented_observability_permissions():
    granted = {action for statement in runtime_statements() for action in actions(statement)}
    metrics = [s for s in runtime_statements() if "cloudwatch:PutMetricData" in actions(s)]

    assert {
        "xray:PutTraceSegments",
        "xray:PutTelemetryRecords",
        "xray:GetSamplingRules",
        "xray:GetSamplingTargets",
        "logs:DescribeLogStreams",
        "logs:DescribeLogGroups",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
        "logs:PutResourcePolicy",
    } <= granted
    assert metrics[0]["Condition"] == {
        "StringEquals": {"cloudwatch:namespace": "bedrock-agentcore"}
    }


def test_the_runtime_role_cannot_create_its_log_group():
    """CloudFormation's encrypted RuntimeLogs must be the only creator of the group.

    When the role held ``logs:CreateLogGroup``, AgentCore created ``<runtime-id>-DEFAULT``
    itself about two seconds after the Runtime existed; RuntimeLogs then failed with
    "already exists" and the stack rolled back (development account, 27 September 2026).
    """
    granted = [action for statement in runtime_statements() for action in actions(statement)]
    logs = RESOURCES["RuntimeLogs"]

    assert [pattern for pattern in granted if grants(pattern, "logs:CreateLogGroup")] == []
    assert logs["Type"] == "AWS::Logs::LogGroup"
    assert logs["Properties"] == {
        "LogGroupName": {
            "Sub": "/aws/bedrock-agentcore/runtimes/${Runtime.AgentRuntimeId}-DEFAULT"
        },
        "RetentionInDays": 14,
        "KmsKeyId": {"GetAtt": "LogsKey.Arn"},
    }


@pytest.mark.parametrize(
    "template", ["templates/agentcore-live.yaml", "deploy/templates/eval-skills-live-agent.yml"]
)
def test_the_runtime_opentelemetry_log_stream_exists_before_the_first_run(template):
    """The Runtime's OTLP log exporter writes to ``otel-rt-logs`` and never creates it.

    On the 23 November 2026 event the stream appeared only when the metrics exporter's first
    flush created it, about 12 minutes after the Runtime started; until then every OTLP log
    batch was refused with 400, and the first comparison's log records never reached
    Observability. CloudFormation creates the stream with the group instead, in the
    development template and in the event's.
    """
    resources = yaml.load((ROOT / template).read_text(), Loader=TemplateLoader)["Resources"]  # noqa: S506
    stream = resources["RuntimeOtelLogStream"]

    assert stream["Type"] == "AWS::Logs::LogStream"
    assert stream.get("Condition") == resources["RuntimeLogs"].get("Condition")
    assert stream["Properties"] == {
        "LogGroupName": {"Ref": "RuntimeLogs"},
        "LogStreamName": "otel-rt-logs",
    }


def test_every_policy_the_runtime_role_holds_is_declared_in_the_template():
    """A managed policy the template does not define (AWS-managed or imported) is opaque.

    The guards above read statements, so a policy whose statements are not in this file
    could grant logs:CreateLogGroup or a data read unseen.
    """
    _documents, opaque = role_policy_documents(RESOURCES, "RuntimeRole")

    assert opaque == []


def _grant(action):
    return {
        "Version": "2012-10-17",
        "Statement": {"Effect": "Allow", "Action": action, "Resource": "*"},
    }


ROLE = {"Type": "AWS::IAM::Role", "Properties": {"Policies": []}}
EXTRA = {"Ref": "RuntimeExtra"}
ATTACHMENTS = {
    "separate policy": {
        "RuntimeExtra": {
            "Type": "AWS::IAM::Policy",
            "Properties": {"Roles": [{"Ref": "RuntimeRole"}], "PolicyDocument": _grant("logs:*")},
        }
    },
    "role policy": {
        "RuntimeExtra": {
            "Type": "AWS::IAM::RolePolicy",
            "Properties": {
                "RoleName": {"Ref": "RuntimeRole"},
                "PolicyDocument": _grant(["logs:CreateLogGroup"]),
            },
        }
    },
    "managed policy naming the role": {
        "RuntimeExtra": {
            "Type": "AWS::IAM::ManagedPolicy",
            "Properties": {
                "Roles": [{"Ref": "RuntimeRole"}],
                "PolicyDocument": _grant("logs:Create*"),
            },
        }
    },
    "managed policy listed by the role": {
        "RuntimeRole": {**ROLE, "Properties": {"ManagedPolicyArns": [EXTRA]}},
        "RuntimeExtra": {
            "Type": "AWS::IAM::ManagedPolicy",
            "Properties": {"PolicyDocument": _grant("logs:CreateLogGroup")},
        },
    },
}


@pytest.mark.parametrize("route", list(ATTACHMENTS))
def test_the_scan_reads_policies_attached_outside_the_role(route):
    resources = {"RuntimeRole": ROLE, **ATTACHMENTS[route]}
    documents, opaque = role_policy_documents(resources, "RuntimeRole")
    granted = [action for statement in statements(documents) for action in actions(statement)]

    assert opaque == []
    assert any(grants(pattern, "logs:CreateLogGroup") for pattern in granted)


def test_the_scan_reports_a_managed_policy_it_cannot_read_and_ignores_other_roles():
    aws_managed = "arn:aws:iam::aws:policy/CloudWatchLogsFullAccess"
    resources = {
        "RuntimeRole": {**ROLE, "Properties": {"ManagedPolicyArns": [aws_managed]}},
        "OtherRole": ROLE,
        "OtherPolicy": {
            "Type": "AWS::IAM::Policy",
            "Properties": {"Roles": [{"Ref": "OtherRole"}], "PolicyDocument": _grant("logs:*")},
        },
    }

    assert role_policy_documents(resources, "RuntimeRole") == ([], [aws_managed])


def test_the_runtime_is_configured_with_the_gateway_and_unified_traces():
    environment = RESOURCES["Runtime"]["Properties"]["EnvironmentVariables"]

    assert environment["AGENTEATS_GATEWAY_URL"] == {"Ref": "GatewayUrl"}
    assert environment["UNIFIED_TRACES_DESTINATION_ENABLED"] == "true"
    # Message content stays out of spans; tool spans still carry arguments and results.
    assert environment["OTEL_SEMCONV_STABILITY_OPT_IN"] == "gen_ai_unredacted_attributes="
    assert environment["OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"] == "false"
    assert TEMPLATE["Parameters"]["GatewayUrl"]["AllowedPattern"].startswith("https://")
    assert "Default" not in TEMPLATE["Parameters"]["GatewayUrl"]
    assert "Default" not in TEMPLATE["Parameters"]["GatewayArn"]


def test_the_runtime_is_told_the_source_revision_its_image_was_built_from():
    parameter = TEMPLATE["Parameters"]["SourceRevision"]
    assert "Default" not in parameter
    assert parameter["AllowedPattern"] == "^[0-9a-f]{40}$"
    environment = RESOURCES["Runtime"]["Properties"]["EnvironmentVariables"]
    assert environment["WORKSHOP_SOURCE_REVISION"] == {"Ref": "SourceRevision"}


def test_dev_build_uses_the_published_commit_without_staging_buckets():
    build = RESOURCES["Build"]["Properties"]
    assert build["Source"]["Type"] == "GITHUB"
    assert build["Source"]["Location"] == (
        "https://github.com/aws-samples/sample-eval-driven-agent-skills-for-aurora-postgresql.git"
    )
    assert build["SourceVersion"] == {"Ref": "SourceRevision"}
    variables = {v["Name"]: v["Value"] for v in build["Environment"]["EnvironmentVariables"]}
    assert (
        variables["IMAGE_TAG"] == variables["EXPECTED_SOURCE_REVISION"] == {"Ref": "SourceRevision"}
    )
    assert not any(r["Type"].startswith("AWS::S3::") for r in RESOURCES.values())
    documents, opaque = role_policy_documents(RESOURCES, "BuildRole")
    assert not opaque
    assert not any(a.startswith("s3:") for s in statements(documents) for a in actions(s))


def test_dev_build_refuses_a_different_checkout_before_building(tmp_path):
    import os
    import subprocess

    spec = yaml.safe_load((ROOT / "agents/agentcore-runtime/buildspec.yml").read_text())
    commands = spec["phases"]["pre_build"]["commands"]
    check = next(c for c in commands if "CODEBUILD_RESOLVED_SOURCE_VERSION" in c)
    for resolved, expected in [("a" * 40, 0), ("b" * 40, 1)]:
        result = subprocess.run(  # noqa: S603 - repository buildspec command under test
            ["/bin/sh", "-c", check],
            cwd=tmp_path,
            env={
                **os.environ,
                "EXPECTED_SOURCE_REVISION": "a" * 40,
                "CODEBUILD_RESOLVED_SOURCE_VERSION": resolved,
            },
            check=False,
        )
        assert result.returncode == expected
