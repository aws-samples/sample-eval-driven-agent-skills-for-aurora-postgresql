"""Least-privilege contract for the source-preview participant role."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECKER = ROOT / "scripts" / "check-iam-policy.py"
STATIC_POLICY = ROOT / "static" / "iam-policy.json"
TEMPLATE = ROOT / "templates" / "aurora-serverless-v2.yaml"
CONTENTSPEC = ROOT / "contentspec.yaml"
DEPLOY = ROOT / "scripts" / "deploy-aurora.sh"


def _yaml_mapping_block(source: str, key: str, *, indent: int) -> str:
    """Return one source block without requiring a CloudFormation tag loader."""
    prefix = " " * indent
    marker = f"{prefix}{key}:"
    lines = source.splitlines()
    start = next(index for index, line in enumerate(lines) if line == marker)
    end = len(lines)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        if line.startswith(prefix) and not line.startswith(prefix + " "):
            if line and not line.lstrip().startswith("#"):
                end = index
                break
    return "\n".join(lines[start:end])


def _policy(*, action: str, resource: str | list[str]) -> dict[str, Any]:
    return {
        "Version": "2012-10-17",
        "Statement": [
            {
                "Sid": "Fixture",
                "Effect": "Allow",
                "Action": action,
                "Resource": resource,
            }
        ],
    }


SPANS = "arn:aws:logs:us-east-1:123456789012:log-group:aws/spans"
RUNTIME_LOGS = "arn:aws:logs:us-east-1:123456789012:log-group:/aws/bedrock-agentcore/runtimes/*"


def _static_statement(policy: dict, sid: str) -> dict:
    return next(item for item in policy["Statement"] if item["Sid"] == sid)


def _run_checker(path: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed interpreter and checked-in script
        [sys.executable, str(CHECKER), str(path)],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )


def _run_full_checker(
    policy_path: Path,
    template_path: Path,
    contentspec_path: Path,
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed interpreter and checked-in script
        [
            sys.executable,
            str(CHECKER),
            str(policy_path),
            str(template_path),
            str(contentspec_path),
        ],
        cwd=ROOT,
        check=False,
        capture_output=True,
        text=True,
    )


@pytest.mark.parametrize(
    "resource",
    [
        "arn:aws:rds:us-east-1:123456789012:cluster:*",
        "arn:aws:rds:us-east-1:123456789012:cluster:worksho?",
    ],
)
def test_checker_rejects_embedded_resource_wildcards(tmp_path: Path, resource: str) -> None:
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(
        json.dumps(_policy(action="rds-data:ExecuteStatement", resource=resource))
    )

    result = _run_full_checker(policy_path, TEMPLATE, CONTENTSPEC)

    assert result.returncode == 1
    assert "embedded wildcard" in result.stderr


def test_checker_allows_documented_bare_wildcard_actions(tmp_path: Path) -> None:
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(_policy(action="cloudwatch:GetMetricData", resource="*")))

    result = _run_checker(policy_path)

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize(
    "action",
    [
        "secretsmanager:*Secret*",
        "rds:ModifyDB*",
        "rds:ModifyDBInstance",
    ],
)
def test_checker_rejects_action_wildcards_and_unlisted_mutations(
    tmp_path: Path,
    action: str,
) -> None:
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(_policy(action=action, resource="*")))

    result = _run_checker(policy_path)

    assert result.returncode == 1
    assert "not in the exact workshop action allowlist" in result.stderr


@pytest.mark.parametrize(
    "mutate,expected",
    [
        (
            lambda source: source.replace(
                "\n\n  # -- AgentEats Scenario Runner",
                """
          - Sid: SmuggledMutation
            Effect: Allow
            Action: secretsmanager:PutSecretValue
            Resource: !Ref DbSecret

  # -- AgentEats Scenario Runner""",
                1,
            ),
            "stack policy statement",
        ),
        (
            lambda source: source.replace(
                "\n\n  # -- AgentEats Scenario Runner",
                """
          - Sid: SmuggledNotAction
            Effect: Allow
            NotAction: secretsmanager:DeleteSecret
            Resource: !Ref DbSecret

  # -- AgentEats Scenario Runner""",
                1,
            ),
            "NotAction/NotResource",
        ),
        (
            lambda source: source.replace(
                """  HasParticipantRole: !And
    - !Condition ParticipantRoleProvided
    - !Condition ParticipantRoleBelongsToStackAccount""",
                "  HasParticipantRole: !Condition ParticipantRoleProvided",
                1,
            ),
            "same-account participant condition",
        ),
        (
            lambda source: source.replace(
                """  ParticipantRoleBelongsToStackAccount: !Equals
    - !Select [4, !Split [":", !Join ["", [!Ref ParticipantRoleArn, "::::"]]]]
    - !Ref AWS::AccountId""",
                (
                    "  ParticipantRoleBelongsToStackAccount: "
                    '!Not [!Equals [!Ref ParticipantRoleArn, ""]]'
                ),
                1,
            ),
            "exact participant role account extraction",
        ),
    ],
)
def test_checker_validates_the_stack_attached_policy_structurally(
    tmp_path: Path,
    mutate,
    expected: str,
) -> None:
    template_path = tmp_path / "template.yaml"
    template_path.write_text(mutate(TEMPLATE.read_text()))

    result = _run_full_checker(STATIC_POLICY, template_path, CONTENTSPEC)

    assert result.returncode == 1
    assert expected in result.stderr


@pytest.mark.parametrize("mutation", ["add", "replace"])
def test_checker_rejects_additional_or_substituted_bedrock_models(
    tmp_path: Path,
    mutation: str,
) -> None:
    policy = json.loads(STATIC_POLICY.read_text())
    if mutation == "add":
        policy["Statement"].append(
            {
                "Sid": "UseAdditionalFoundationModel",
                "Effect": "Allow",
                "Action": "bedrock:InvokeModel",
                "Resource": "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-pro-v1:0",
            }
        )
    else:
        statement = next(
            item
            for item in policy["Statement"]
            if item["Sid"] == "InvokeSonnetRegionalFoundationModel"
        )
        statement["Resource"] = "arn:aws:bedrock:us-east-1::foundation-model/amazon.nova-pro-v1:0"
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(policy))

    result = _run_full_checker(policy_path, TEMPLATE, CONTENTSPEC)

    assert result.returncode == 1
    assert "static policy" in result.stderr


def test_static_policy_has_no_embedded_resource_wildcards() -> None:
    policy = json.loads(STATIC_POLICY.read_text())
    embedded: list[tuple[str, str]] = []
    for statement in policy["Statement"]:
        resources = statement["Resource"]
        if not isinstance(resources, list):
            resources = [resources]
        for resource in resources:
            resource = resource.replace("{{.AccountId}}", "123456789012")
            if resource != "*" and any(character in resource for character in "*?"):
                embedded.append((statement["Sid"], resource))

    assert embedded == [
        ("QueryAgentSpansAndRuntimeLogs", SPANS + ":*"),
        ("QueryAgentSpansAndRuntimeLogs", RUNTIME_LOGS),
    ]


def test_stack_owned_aurora_resources_are_not_in_the_static_policy() -> None:
    policy = json.loads(STATIC_POLICY.read_text())
    sids = {statement["Sid"] for statement in policy["Statement"]}
    actions = {
        action
        for statement in policy["Statement"]
        for action in (
            statement["Action"] if isinstance(statement["Action"], list) else [statement["Action"]]
        )
    }

    assert "RunSqlOverTheDataApi" not in sids
    assert "ReadTheGeneratedClusterCredentials" not in sids
    assert "ReadDatabaseInsightsThroughThePerformanceInsightsApi" not in sids
    assert "cloudformation:ListStacks" not in actions


def test_bedrock_global_inference_resources_are_exact_and_conditioned() -> None:
    policy = json.loads(STATIC_POLICY.read_text())
    statements = {
        statement["Sid"]: statement
        for statement in policy["Statement"]
        if statement["Sid"].startswith("Invoke")
    }

    for model in ("Opus", "Sonnet"):
        profile = statements[f"Invoke{model}InferenceProfile"]
        regional = statements[f"Invoke{model}RegionalFoundationModel"]
        global_model = statements[f"Invoke{model}GlobalFoundationModel"]

        assert profile["Condition"]["StringEquals"]["aws:RequestedRegion"] == "us-east-1"
        assert regional["Condition"]["StringEquals"]["aws:RequestedRegion"] == "us-east-1"
        assert global_model["Condition"]["StringEquals"]["aws:RequestedRegion"] == "unspecified"
        assert (
            regional["Condition"]["StringEquals"]["bedrock:InferenceProfileArn"]
            == profile["Resource"]
        )
        assert (
            global_model["Condition"]["StringEquals"]["bedrock:InferenceProfileArn"]
            == profile["Resource"]
        )
        assert ":us-east-1:" in profile["Resource"]
        assert ":us-east-1::foundation-model/" in regional["Resource"]
        assert ":bedrock:::foundation-model/" in global_model["Resource"]


def test_template_attaches_exact_stack_resources_to_the_participant_role() -> None:
    template = TEMPLATE.read_text()
    participant_parameter = _yaml_mapping_block(template, "ParticipantRoleArn", indent=2)
    participant_policy = _yaml_mapping_block(template, "ParticipantAuroraAccess", indent=2)

    required_fragments = (
        "ParticipantRoleArn:",
        "HasParticipantRole:",
        "ParticipantAuroraAccess:",
        "Type: AWS::IAM::Policy",
        'Roles: [!Select [1, !Split ["/", !Ref ParticipantRoleArn]]]',
        'Resource: !Sub "arn:${AWS::Partition}:rds:${AWS::Region}:${AWS::AccountId}:cluster:${DbCluster}"',
        "Resource: !Ref DbSecret",
        'Resource: !Sub "arn:${AWS::Partition}:pi:${AWS::Region}:${AWS::AccountId}:metrics/rds/${DbInstance.DbiResourceId}"',
    )
    for fragment in required_fragments:
        assert fragment in template
    assert 'Default: ""' in participant_parameter
    assert "Condition: HasParticipantRole" in participant_policy
    assert 'ParticipantRoleProvided: !Not [!Equals [!Ref ParticipantRoleArn, ""]]' in template
    assert "ParticipantRoleBelongsToStackAccount:" in template
    assert "!Ref AWS::AccountId" in template
    assert "!Condition ParticipantRoleBelongsToStackAccount" in template
    resource_lines = [
        line.strip()
        for line in participant_policy.splitlines()
        if line.strip().startswith("Resource:")
    ]
    assert len(resource_lines) == 3
    assert all("*" not in line and "?" not in line for line in resource_lines)
    assert "pi:ListAvailableResourceDimensions" not in template
    assert "pi:ListAvailableResourceMetrics" not in template


def test_contentspec_passes_the_workshop_studio_participant_role() -> None:
    contentspec = CONTENTSPEC.read_text()

    assert "templateParameter: ParticipantRoleArn" in contentspec
    assert 'defaultValue: "{{.ParticipantRoleArn}}"' in contentspec


def test_standalone_deploy_acknowledges_the_template_iam_resources() -> None:
    deploy = DEPLOY.read_text()

    assert "--capabilities CAPABILITY_NAMED_IAM" in deploy


def test_the_static_policy_passes_the_full_boundary_check() -> None:
    result = _run_full_checker(STATIC_POLICY, TEMPLATE, CONTENTSPEC)

    assert result.returncode == 0, result.stderr
    assert "15 static statements" in result.stdout


@pytest.mark.parametrize(
    "action",
    [
        "xray:*",
        "xray:Get*",
        "xray:PutTraceSegments",
        "xray:UpdateTraceSegmentDestination",
        "xray:UpdateIndexingRule",
        "logs:*",
        "logs:Get*",
        "logs:PutLogEvents",
        "logs:CreateLogGroup",
        "logs:DeleteLogGroup",
        "logs:PutRetentionPolicy",
    ],
)
def test_checker_rejects_wildcards_and_writes_on_trace_services(
    tmp_path: Path,
    action: str,
) -> None:
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(_policy(action=action, resource=SPANS)))

    result = _run_checker(policy_path)

    assert result.returncode == 1
    assert "the participant may only read traces" in result.stderr


@pytest.mark.parametrize(
    ("resource", "expected"),
    [
        ("*", "granted on Resource '*'"),
        ("arn:aws:logs:us-east-1:123456789012:log-group:*", "embedded wildcard"),
        ("arn:aws:logs:us-east-1:123456789012:log-group:/aws/lambda/*", "embedded wildcard"),
        (
            "arn:aws:logs:us-east-1:123456789012:log-group:/aws/bedrock-agentcore/*",
            "embedded wildcard",
        ),
    ],
)
def test_checker_rejects_span_queries_beyond_the_trace_log_groups(
    tmp_path: Path,
    resource: str,
    expected: str,
) -> None:
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(_policy(action="logs:StartQuery", resource=resource)))

    result = _run_checker(policy_path)

    assert result.returncode == 1
    assert expected in result.stderr
    assert "allowlist" not in result.stderr


def test_checker_allows_span_queries_on_the_trace_log_groups(tmp_path: Path) -> None:
    policy_path = tmp_path / "policy.json"
    policy = _policy(action="logs:StartQuery", resource=[SPANS + ":*", RUNTIME_LOGS])
    policy_path.write_text(json.dumps(policy))

    result = _run_checker(policy_path)

    assert result.returncode == 0, result.stderr


def test_checker_refuses_the_runtime_log_prefix_for_other_actions(tmp_path: Path) -> None:
    policy_path = tmp_path / "policy.json"
    policy = _policy(action="rds:DescribeDBClusters", resource=RUNTIME_LOGS)
    policy_path.write_text(json.dumps(policy))

    result = _run_checker(policy_path)

    assert result.returncode == 1
    assert "embedded wildcard" in result.stderr


LOGS_DECRYPT = {
    "StringEquals": {"kms:ViaService": "logs.us-east-1.amazonaws.com"},
    "StringLike": {"kms:EncryptionContext:aws:logs:arn": [SPANS, RUNTIME_LOGS]},
}


@pytest.mark.parametrize(
    ("resource", "condition"),
    [
        ("*", None),
        ("arn:aws:kms:us-east-1:123456789012:key/1234abcd-12ab-34cd-56ef-1234567890ab", None),
        ("*", {"StringEquals": LOGS_DECRYPT["StringEquals"]}),
        ("*", {"StringLike": LOGS_DECRYPT["StringLike"]}),
        (
            "*",
            {
                "StringEquals": {"kms:ViaService": "xray.us-east-1.amazonaws.com"},
                "StringLike": LOGS_DECRYPT["StringLike"],
            },
        ),
        (
            "*",
            {
                "StringEquals": LOGS_DECRYPT["StringEquals"],
                "StringLike": {"kms:EncryptionContext:aws:logs:arn": [SPANS]},
            },
        ),
    ],
)
def test_checker_refuses_a_kms_action_without_the_cloudwatch_logs_condition(
    tmp_path: Path,
    resource: str,
    condition: dict | None,
) -> None:
    policy = _policy(action="kms:Decrypt", resource=resource)
    if condition is not None:
        policy["Statement"][0]["Condition"] = condition
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(policy))

    result = _run_checker(policy_path)

    assert result.returncode == 1
    assert "only through CloudWatch Logs" in result.stderr
    assert "allowlist" not in result.stderr


def test_checker_allows_decrypt_only_through_cloudwatch_logs(tmp_path: Path) -> None:
    policy = _policy(action="kms:Decrypt", resource="*")
    policy["Statement"][0]["Condition"] = LOGS_DECRYPT
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(policy))

    result = _run_checker(policy_path)

    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("action", ["kms:Encrypt", "kms:GenerateDataKey", "kms:*"])
def test_checker_refuses_other_kms_actions_even_with_the_condition(
    tmp_path: Path,
    action: str,
) -> None:
    policy = _policy(action=action, resource="*")
    policy["Statement"][0]["Condition"] = LOGS_DECRYPT
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(policy))

    result = _run_checker(policy_path)

    assert result.returncode == 1
    assert "not in the exact workshop action allowlist" in result.stderr


def _without_condition(statement: dict) -> None:
    del statement["Condition"]


@pytest.mark.parametrize(
    ("sid", "mutate"),
    [
        ("ViewLiveComparisonTraces", _without_condition),
        ("ViewLiveComparisonTraces", lambda s: s["Action"].append("xray:GetServiceGraph")),
        ("QueryAgentSpansAndRuntimeLogs", lambda s: s["Resource"].append(RUNTIME_LOGS[:-2] + "x")),
        ("QueryAgentSpansAndRuntimeLogs", lambda s: s["Action"].append("logs:FilterLogEvents")),
        ("QueryAgentSpansAndRuntimeLogs", lambda s: s["Resource"].__setitem__(0, SPANS)),
        ("ListLogGroupsForTraceQueries", lambda s: s.update(Action="logs:DescribeLogStreams")),
        ("ListLogGroupsForTraceQueries", _without_condition),
        ("DecryptTraceLogsThroughCloudWatchLogs", _without_condition),
        (
            "DecryptTraceLogsThroughCloudWatchLogs",
            lambda s: s["Condition"]["StringLike"][
                "kms:EncryptionContext:aws:logs:arn"
            ].__setitem__(0, SPANS + ":*"),
        ),
        (
            "DecryptTraceLogsThroughCloudWatchLogs",
            lambda s: s["Condition"]["StringLike"].update(
                {"kms:EncryptionContext:aws:logs:arn": "arn:aws:logs:us-east-1:*"}
            ),
        ),
    ],
)
def test_checker_pins_the_trace_statements_exactly(tmp_path: Path, sid: str, mutate) -> None:
    policy = json.loads(STATIC_POLICY.read_text())
    mutate(_static_statement(policy, sid))
    policy_path = tmp_path / "policy.json"
    policy_path.write_text(json.dumps(policy))

    result = _run_full_checker(policy_path, TEMPLATE, CONTENTSPEC)

    assert result.returncode == 1
    assert sid in result.stderr
