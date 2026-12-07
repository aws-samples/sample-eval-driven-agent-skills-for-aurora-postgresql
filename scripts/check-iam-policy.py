#!/usr/bin/env python3
"""Assert the Workshop Studio participant policy stays least-privilege.

``static/iam-policy.json`` is the pre-provisioning half of the participant
boundary. Stack-owned Aurora resources are attached exactly by
``templates/aurora-serverless-v2.yaml`` once their ARNs exist. Both are the kind
of files that get widened under time pressure — one ``"bedrock:*"`` or
``cluster:*`` to unblock a failing lab and the tightening is gone without a
regression check.

This runs offline: it is a structural check on the static JSON, the
stack-attached policy source, and the contentspec wiring, not an AWS call. For
the semantic check (do these actions exist, are the ARNs well formed) run:

    sed 's/{{\\.AccountId}}/123456789012/g' static/iam-policy.json > /tmp/p.json
    aws accessanalyzer validate-policy \\
      --policy-document file:///tmp/p.json --policy-type IDENTITY_POLICY

which needs credentials and so cannot be a pre-commit hook.

One optional policy path supports static-policy fixtures. Three paths validate a
policy, template, and contentspec fixture together. Exit status 0 if the
boundary holds, 1 with a specific reason if not.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import yaml
from yaml.constructor import ConstructorError
from yaml.resolver import BaseResolver

ROOT = Path(__file__).resolve().parent.parent
POLICY = ROOT / "static" / "iam-policy.json"
TEMPLATE = ROOT / "templates" / "aurora-serverless-v2.yaml"
CONTENTSPEC = ROOT / "contentspec.yaml"

# Studio substitutes this at account-provisioning time; it is not valid IAM JSON,
# so any check on resource ARNs has to resolve it first.
ACCOUNT_PLACEHOLDER = "{{.AccountId}}"
VALIDATION_ACCOUNT_ID = "123456789012"

# The two log groups a live-comparison trace lives in: Transaction Search's span log group,
# and the AgentCore Runtime's own log group, whose name carries a runtime ID that AgentCore
# assigns when the event's stack creates the Runtime, after this policy is attached. In a
# dedicated Workshop Studio account the prefix matches only the event's one Runtime; in a
# shared account it matches every Runtime. Naming the exact group needs a statement that the
# stack creating the Runtime attaches.
SPANS_LOG_GROUP = f"arn:aws:logs:us-east-1:{VALIDATION_ACCOUNT_ID}:log-group:aws/spans"
RUNTIME_LOG_GROUPS = (
    f"arn:aws:logs:us-east-1:{VALIDATION_ACCOUNT_ID}:log-group:/aws/bedrock-agentcore/runtimes/*"
)
TRACE_LOG_GROUPS = [SPANS_LOG_GROUP, RUNTIME_LOG_GROUPS]
# IAM query resources use the suffixed ARN; the KMS encryption context does not.
TRACE_QUERY_RESOURCES = [f"{SPANS_LOG_GROUP}:*", RUNTIME_LOG_GROUPS]

# The only X-Ray and CloudWatch Logs actions the participant may hold. Each is Read or List
# in the Service Authorization Reference and serves the CloudWatch trace view or the GenAI
# Observability pages. A wildcard or any other action on either service (PutTraceSegments,
# UpdateIndexingRule, PutLogEvents, DeleteLogGroup, ...) fails even if someone allowlists it.
TRACE_READS = {
    "xray": {
        "xray:batchgettraces",
        "xray:batchgettracesummarybyid",
        "xray:getdistincttracegraphs",
        "xray:getgroups",
        "xray:getinsightsummaries",
        "xray:getservicegraph",
        "xray:getretrievedtracesgraph",
        "xray:gettracegraph",
        "xray:gettracesegmentdestination",
        "xray:gettracesummaries",
        "xray:listretrievedtraces",
        "xray:starttraceretrieval",
    },
    "logs": {"logs:describeloggroups", "logs:getqueryresults", "logs:startquery"},
}
SPAN_QUERIES = {"logs:getqueryresults", "logs:startquery"}

# CloudWatch Logs reads a log group encrypted with a customer managed key only when the
# caller may decrypt with it. The event's stack creates that key after this policy exists,
# so no key ARN can be named and the condition is the scope: CloudWatch Logs
# (kms:ViaService) decrypting data whose encryption context is one of the two trace log
# groups (kms:EncryptionContext:aws:logs:arn, the log group ARN CloudWatch Logs supplies).
# Every KMS action, on any resource, must carry exactly this condition.
KMS_CONDITION = {
    "StringEquals": {"kms:ViaService": "logs.us-east-1.amazonaws.com"},
    "StringLike": {"kms:EncryptionContext:aws:logs:arn": TRACE_LOG_GROUPS},
}

# Exact action sets are stronger than a service allowlist plus a mutation
# denylist: a new write action cannot slip through merely because its service is
# already used elsewhere in the workshop.
STATIC_ALLOWED_ACTIONS = {
    "bedrock:createfoundationmodelagreement",
    "bedrock:getfoundationmodel",
    "bedrock:getfoundationmodelavailability",
    "bedrock:getinferenceprofile",
    "bedrock:getusecaseformodelaccess",
    "bedrock:invokemodel",
    "bedrock:invokemodelwithresponsestream",
    "bedrock:listfoundationmodelagreementoffers",
    "bedrock:listfoundationmodels",
    "bedrock:listinferenceprofiles",
    "bedrock:putusecaseformodelaccess",
    "cloudformation:describestacks",
    "cloudwatch:getmetricdata",
    "cloudwatch:getmetricstatistics",
    "cloudwatch:listmetrics",
    "geo-routes:calculateroutes",
    "kms:decrypt",
    "rds:describedbclusters",
    "rds:describedbinstances",
    *TRACE_READS["xray"],
    *TRACE_READS["logs"],
}


STATIC_EXPECTED_STATEMENTS: dict[str, dict[str, Any]] = {
    "ReadStackOutputsForEnvFile": {
        "actions": {"cloudformation:describestacks"},
        "resource": "*",
    },
    "SeeClusterStateWhileWaitingForResume": {
        "actions": {"rds:describedbclusters", "rds:describedbinstances"},
        "resource": "*",
    },
    "ReadRdsAndBusinessMetrics": {
        "actions": {
            "cloudwatch:getmetricdata",
            "cloudwatch:getmetricstatistics",
            "cloudwatch:listmetrics",
        },
        "resource": "*",
    },
    "ViewLiveComparisonTraces": {
        "actions": TRACE_READS["xray"],
        "resource": "*",
        "condition": {"StringEquals": {"aws:RequestedRegion": "us-east-1"}},
    },
    "QueryAgentSpansAndRuntimeLogs": {
        "actions": SPAN_QUERIES,
        "resource": TRACE_QUERY_RESOURCES,
    },
    "ListLogGroupsForTraceQueries": {
        "actions": {"logs:describeloggroups"},
        "resource": "*",
        "condition": {"StringEquals": {"aws:RequestedRegion": "us-east-1"}},
    },
    "DecryptTraceLogsThroughCloudWatchLogs": {
        "actions": {"kms:decrypt"},
        "resource": "*",
        "condition": KMS_CONDITION,
    },
    "CalculateHeroDeliveryRoutes": {
        "actions": {"geo-routes:calculateroutes"},
        "resource": "*",
    },
    "CheckAndRequestModelAccess": {
        "actions": {
            "bedrock:createfoundationmodelagreement",
            "bedrock:getfoundationmodel",
            "bedrock:getfoundationmodelavailability",
            "bedrock:getinferenceprofile",
            "bedrock:getusecaseformodelaccess",
            "bedrock:listfoundationmodelagreementoffers",
            "bedrock:listfoundationmodels",
            "bedrock:listinferenceprofiles",
            "bedrock:putusecaseformodelaccess",
        },
        "resource": "*",
    },
}


def add_expected_model_statements(label: str, model_id: str) -> None:
    profile = (
        f"arn:aws:bedrock:us-east-1:{VALIDATION_ACCOUNT_ID}:inference-profile/global.{model_id}"
    )
    actions = {"bedrock:invokemodel", "bedrock:invokemodelwithresponsestream"}
    STATIC_EXPECTED_STATEMENTS.update(
        {
            f"Invoke{label}InferenceProfile": {
                "actions": actions,
                "resource": profile,
                "condition": {"StringEquals": {"aws:RequestedRegion": "us-east-1"}},
            },
            f"Invoke{label}RegionalFoundationModel": {
                "actions": actions,
                "resource": f"arn:aws:bedrock:us-east-1::foundation-model/{model_id}",
                "condition": {
                    "StringEquals": {
                        "aws:RequestedRegion": "us-east-1",
                        "bedrock:InferenceProfileArn": profile,
                    }
                },
            },
            f"Invoke{label}GlobalFoundationModel": {
                "actions": actions,
                "resource": f"arn:aws:bedrock:::foundation-model/{model_id}",
                "condition": {
                    "StringEquals": {
                        "aws:RequestedRegion": "unspecified",
                        "bedrock:InferenceProfileArn": profile,
                    }
                },
            },
        }
    )


add_expected_model_statements("Opus", "anthropic.claude-opus-5")
add_expected_model_statements("Sonnet", "anthropic.claude-sonnet-5")


STACK_ALLOWED_ACTIONS = {
    "pi:describedimensionkeys",
    "pi:getdimensionkeydetails",
    "pi:getresourcemetrics",
    "rds-data:begintransaction",
    "rds-data:committransaction",
    "rds-data:executestatement",
    "rds-data:rollbacktransaction",
    "secretsmanager:describesecret",
    "secretsmanager:getsecretvalue",
}

STACK_EXPECTED_STATEMENTS: dict[str, dict[str, Any]] = {
    "RunSqlOverTheDataApi": {
        "actions": {
            "rds-data:begintransaction",
            "rds-data:committransaction",
            "rds-data:executestatement",
            "rds-data:rollbacktransaction",
        },
        "resource": {
            "Sub": (
                "arn:${AWS::Partition}:rds:${AWS::Region}:${AWS::AccountId}:cluster:${DbCluster}"
            )
        },
    },
    "ReadTheGeneratedClusterCredentials": {
        "actions": {
            "secretsmanager:describesecret",
            "secretsmanager:getsecretvalue",
        },
        "resource": {"Ref": "DbSecret"},
    },
    "ReadWriterDatabaseInsights": {
        "actions": {
            "pi:describedimensionkeys",
            "pi:getdimensionkeydetails",
            "pi:getresourcemetrics",
        },
        "resource": {
            "Sub": (
                "arn:${AWS::Partition}:pi:${AWS::Region}:"
                "${AWS::AccountId}:metrics/rds/${DbInstance.DbiResourceId}"
            )
        },
    },
}

# Actions whose resource may legitimately be "*", because the API is either
# account-scoped with no resource type or a list/describe with no ARN to name.
WILDCARD_OK = {
    "cloudformation:describestacks",
    "rds:describedbclusters",
    "rds:describedbinstances",
    "bedrock:listfoundationmodels",
    "bedrock:getfoundationmodel",
    "bedrock:getfoundationmodelavailability",
    "bedrock:listinferenceprofiles",
    "bedrock:getinferenceprofile",
    "bedrock:listfoundationmodelagreementoffers",
    "bedrock:createfoundationmodelagreement",
    "bedrock:getusecaseformodelaccess",
    "bedrock:putusecaseformodelaccess",
    # Neither CloudWatch metric read has a resource type in IAM, so an ARN
    # cannot be written for them. Both are reads and cannot reach outside the
    # participant's own account.
    "cloudwatch:getmetricdata",
    "cloudwatch:getmetricstatistics",
    "cloudwatch:listmetrics",
    # CalculateRoutes has no resource type. The request is bounded to one
    # origin/destination and returns geometry; it cannot mutate account state.
    "geo-routes:calculateroutes",
    # None of the X-Ray trace reads has a resource type; the statement pins the region.
    *TRACE_READS["xray"],
    # DescribeLogGroups has no resource type; it lists log group names, not their events,
    # and the statement pins the region.
    "logs:describeloggroups",
}

# The one embedded-wildcard resource, and the only actions that may name it.
PREFIX_RESOURCES = {resource: SPAN_QUERIES for resource in TRACE_QUERY_RESOURCES}

errors: list[str] = []


def error(message: str) -> None:
    errors.append(message)


def as_list(value: Any) -> list[Any]:
    """Normalize IAM's string-or-list fields to a list."""
    if value is None:
        return []
    return value if isinstance(value, list) else [value]


def check_statement(
    index: int,
    statement: dict[str, Any],
    *,
    allowed_actions: set[str] = STATIC_ALLOWED_ACTIONS,
) -> None:
    where = statement.get("Sid") or f"statement {index}"

    if statement.get("Effect") != "Allow":
        # Deny statements have inverted semantics (NotAction, wildcard resources
        # are the *point*), so the checks below would misread them. None exist
        # today; fail loudly rather than silently skip a new one.
        error(f"{where}: only Allow statements are handled; review this check before adding Deny")
        return

    if "NotAction" in statement or "NotResource" in statement:
        error(f"{where}: NotAction/NotResource inverts the allowlist — list actions explicitly")

    actions = as_list(statement.get("Action"))
    if not actions:
        error(f"{where}: no Action")
        return

    resources = as_list(statement.get("Resource"))
    if not resources:
        error(f"{where}: no Resource")
    lowered_actions = {action.lower() for action in actions if isinstance(action, str)}
    for resource in resources:
        check_resource(where, resource, lowered_actions)

    for action in actions:
        if not isinstance(action, str):
            error(f"{where}: action values must be strings, got {action!r}")
            continue
        lowered = action.lower()

        if ":" not in action:
            error(f"{where}: malformed action {action!r} (expected 'service:Action')")
            continue

        if lowered not in allowed_actions:
            error(f"{where}: {action!r} is not in the exact workshop action allowlist")
        check_trace_action(where, action)

        kms = check_kms_action(where, action, statement)
        if not kms and "*" in resources and lowered not in WILDCARD_OK:
            error(
                f"{where}: {action!r} is granted on Resource '*' — scope it to an ARN, "
                f"or add it to WILDCARD_OK in this script with a reason"
            )


def check_resource(where: str, resource: Any, actions: set[str]) -> None:
    """Refuse a non-string resource or an embedded wildcard other than the runtime logs."""
    if not isinstance(resource, str):
        error(f"{where}: resource values must be strings, got {resource!r}")
        return
    if resource == "*" or not ("*" in resource or "?" in resource):
        return
    if resource in PREFIX_RESOURCES and actions and actions <= PREFIX_RESOURCES[resource]:
        return
    error(
        f"{where}: embedded wildcard in resource {resource!r} — "
        "use an exact ARN or a documented bare '*' action"
    )


def check_kms_action(where: str, action: str, statement: dict[str, Any]) -> bool:
    """Refuse a KMS action without the exact CloudWatch Logs condition.

    Returns:
        True for any KMS action: its condition, not its resource, is its scope.
    """
    if not action.lower().startswith("kms:"):
        return False
    if statement.get("Condition") != KMS_CONDITION:
        error(
            f"{where}: {action!r} is allowed only through CloudWatch Logs for the trace log "
            "groups — keep the exact kms:ViaService and kms:EncryptionContext:aws:logs:arn "
            "condition"
        )
    return True


def check_trace_action(where: str, action: str) -> None:
    """Refuse a wildcard or anything but a documented read on X-Ray or CloudWatch Logs."""
    service = action.split(":", 1)[0].lower()
    if service in TRACE_READS and action.lower() not in TRACE_READS[service]:
        error(
            f"{where}: {action!r} on {service} — the participant may only read traces and "
            "spans, action by action, with no wildcard or write"
        )


def check_static_contract(statements: list[dict[str, Any]]) -> None:
    """Pin the complete pre-provisioning policy, including the two model IDs."""
    seen: set[str] = set()
    for index, statement in enumerate(statements):
        if not isinstance(statement, dict):
            error(f"static policy statement {index} must be a mapping")
            continue
        sid = statement.get("Sid")
        if sid not in STATIC_EXPECTED_STATEMENTS:
            error(f"static policy statement {sid!r} is not one of the exact workshop statements")
            continue
        if sid in seen:
            error(f"static policy has duplicate Sid {sid!r}")
            continue
        seen.add(sid)
        expected = STATIC_EXPECTED_STATEMENTS[sid]
        expected_keys = {"Sid", "Effect", "Action", "Resource"}
        if "condition" in expected:
            expected_keys.add("Condition")
        if set(statement) != expected_keys:
            error(f"{sid}: static policy statement keys do not match the exact contract")
        actions = as_list(statement.get("Action"))
        lowered_actions = {action.lower() for action in actions if isinstance(action, str)}
        if len(lowered_actions) != len(actions):
            error(f"{sid}: static policy action values must be unique strings")
        if lowered_actions != expected["actions"]:
            error(f"{sid}: static policy actions do not match the exact required set")
        if statement.get("Resource") != expected["resource"]:
            error(f"{sid}: static policy resource is not the exact required resource")
        if statement.get("Condition") != expected.get("condition"):
            error(f"{sid}: static policy condition is not the exact required condition")

    if seen != set(STATIC_EXPECTED_STATEMENTS):
        error(
            "static policy statement set must be exactly the "
            f"{len(STATIC_EXPECTED_STATEMENTS)} workshop statements"
        )


class CfnLoader(yaml.SafeLoader):
    """Safe YAML loader that preserves CloudFormation short-form tags."""


def construct_unique_mapping(
    loader: CfnLoader,
    node: yaml.MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in mapping:
            raise ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"found duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


def construct_cfn_tag(
    loader: CfnLoader,
    tag_suffix: str,
    node: yaml.Node,
) -> dict[str, Any]:
    if isinstance(node, yaml.ScalarNode):
        value: Any = loader.construct_scalar(node)
    elif isinstance(node, yaml.SequenceNode):
        value = loader.construct_sequence(node, deep=True)
    else:
        value = loader.construct_mapping(node, deep=True)
    return {tag_suffix: value}


CfnLoader.add_constructor(BaseResolver.DEFAULT_MAPPING_TAG, construct_unique_mapping)
CfnLoader.add_multi_constructor("!", construct_cfn_tag)


def load_yaml(path: Path, *, label: str) -> Any | None:
    try:
        source = path.read_text()
    except OSError as exc:
        error(f"cannot read {label} {path}: {exc}")
        return None
    try:
        return yaml.load(
            source,
            Loader=CfnLoader,  # noqa: S506 - CfnLoader subclasses SafeLoader
        )
    except yaml.YAMLError as exc:
        error(f"{label} is not valid unique-key YAML: {exc}")
        return None


def check_template(template_path: Path) -> None:
    template = load_yaml(template_path, label="template")
    if not isinstance(template, dict):
        error("template root must be a mapping")
        return

    parameters = template.get("Parameters")
    parameter = parameters.get("ParticipantRoleArn") if isinstance(parameters, dict) else None
    if not isinstance(parameter, dict) or parameter.get("Default") != "":
        error("ParticipantRoleArn must default to empty for standalone deployments")

    conditions = template.get("Conditions")
    expected_provided_condition = {
        "Not": [
            {
                "Equals": [
                    {"Ref": "ParticipantRoleArn"},
                    "",
                ]
            }
        ]
    }
    expected_account_condition = {
        "Equals": [
            {
                "Select": [
                    4,
                    {
                        "Split": [
                            ":",
                            {
                                "Join": [
                                    "",
                                    [
                                        {"Ref": "ParticipantRoleArn"},
                                        "::::",
                                    ],
                                ]
                            },
                        ]
                    },
                ]
            },
            {"Ref": "AWS::AccountId"},
        ]
    }
    expected_attachment_condition = {
        "And": [
            {"Condition": "ParticipantRoleProvided"},
            {"Condition": "ParticipantRoleBelongsToStackAccount"},
        ]
    }
    if (
        not isinstance(conditions, dict)
        or conditions.get("ParticipantRoleProvided") != expected_provided_condition
    ):
        error("ParticipantRoleProvided must be the exact non-empty role check")
    if (
        not isinstance(conditions, dict)
        or conditions.get("ParticipantRoleBelongsToStackAccount") != expected_account_condition
    ):
        error(
            "ParticipantRoleBelongsToStackAccount must use exact participant role account extraction"
        )
    if (
        not isinstance(conditions, dict)
        or conditions.get("HasParticipantRole") != expected_attachment_condition
    ):
        error("HasParticipantRole must include the same-account participant condition")

    resources = template.get("Resources")
    policy = resources.get("ParticipantAuroraAccess") if isinstance(resources, dict) else None
    if not isinstance(policy, dict):
        error("template is missing ParticipantAuroraAccess")
        return
    if policy.get("Type") != "AWS::IAM::Policy":
        error("ParticipantAuroraAccess must remain an AWS::IAM::Policy")
    if policy.get("Condition") != "HasParticipantRole":
        error("ParticipantAuroraAccess must be conditional on HasParticipantRole")

    properties = policy.get("Properties")
    if not isinstance(properties, dict):
        error("ParticipantAuroraAccess.Properties must be a mapping")
        return
    expected_role = [
        {
            "Select": [
                1,
                {"Split": ["/", {"Ref": "ParticipantRoleArn"}]},
            ]
        }
    ]
    if properties.get("Roles") != expected_role:
        error("ParticipantAuroraAccess must attach only to the validated participant role")

    document = properties.get("PolicyDocument")
    statements = document.get("Statement") if isinstance(document, dict) else None
    if not isinstance(document, dict) or document.get("Version") != "2012-10-17":
        error("stack policy must use IAM version 2012-10-17")
    if not isinstance(statements, list):
        error("stack policy Statement must be a list")
        return

    seen: set[str] = set()
    for index, statement in enumerate(statements):
        if not isinstance(statement, dict):
            error(f"stack policy statement {index} must be a mapping")
            continue
        sid = statement.get("Sid")
        if "NotAction" in statement or "NotResource" in statement:
            error(f"{sid or index}: NotAction/NotResource is forbidden in the stack policy")
        if sid not in STACK_EXPECTED_STATEMENTS:
            error(f"stack policy statement {sid!r} is not one of the three exact statements")
            continue
        if sid in seen:
            error(f"stack policy has duplicate Sid {sid!r}")
            continue
        seen.add(sid)
        expected = STACK_EXPECTED_STATEMENTS[sid]
        if statement.get("Effect") != "Allow":
            error(f"{sid}: Effect must be Allow")
        if set(statement) != {"Sid", "Effect", "Action", "Resource"}:
            error(f"{sid}: stack policy statement keys must be Sid, Effect, Action, and Resource")
        actions = as_list(statement.get("Action"))
        lowered_actions = {action.lower() for action in actions if isinstance(action, str)}
        if len(lowered_actions) != len(actions):
            error(f"{sid}: stack policy action values must be unique strings")
        for action in sorted(lowered_actions - STACK_ALLOWED_ACTIONS):
            error(f"stack policy action {action!r} is not in the exact workshop action allowlist")
        if lowered_actions != expected["actions"]:
            error(f"{sid}: stack policy actions do not match the exact required set")
        if statement.get("Resource") != expected["resource"]:
            error(f"{sid}: stack policy resource is not the exact required resource")

    if seen != set(STACK_EXPECTED_STATEMENTS):
        error("stack policy statement set must be exactly the three workshop statements")


def check_contentspec(contentspec_path: Path) -> None:
    contentspec = load_yaml(contentspec_path, label="contentspec")
    if not isinstance(contentspec, dict):
        error("contentspec root must be a mapping")
        return
    infrastructure = contentspec.get("infrastructure")
    templates = (
        infrastructure.get("cloudformationTemplates") if isinstance(infrastructure, dict) else None
    )
    if not isinstance(templates, list):
        error("contentspec infrastructure.cloudformationTemplates must be a list")
        return
    aurora = next(
        (
            entry
            for entry in templates
            if isinstance(entry, dict)
            and entry.get("templateLocation") == "templates/aurora-serverless-v2.yaml"
        ),
        None,
    )
    if not isinstance(aurora, dict):
        error("contentspec does not register the Aurora template")
        return
    parameters = aurora.get("parameters")
    mappings = (
        {
            entry.get("templateParameter"): entry.get("defaultValue")
            for entry in parameters
            if isinstance(entry, dict)
        }
        if isinstance(parameters, list)
        else {}
    )
    if mappings.get("ParticipantRoleArn") != "{{.ParticipantRoleArn}}":
        error("contentspec does not use the Workshop Studio ParticipantRoleArn value")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) not in (0, 1, 3):
        print(
            f"usage: {Path(sys.argv[0]).name} [policy.json [template.yaml contentspec.yaml]]",
            file=sys.stderr,
        )
        return 2
    policy_path = Path(args[0]).resolve() if args else POLICY
    template_path = Path(args[1]).resolve() if len(args) == 3 else TEMPLATE
    contentspec_path = Path(args[2]).resolve() if len(args) == 3 else CONTENTSPEC
    full_boundary = len(args) != 1
    errors.clear()

    try:
        raw = policy_path.read_text()
    except OSError as exc:
        print(f"error: cannot read {policy_path}: {exc}", file=sys.stderr)
        return 1

    # Resolve the Studio placeholder so the document parses and so a bare-'*'
    # account segment cannot hide behind it.
    try:
        policy = json.loads(raw.replace(ACCOUNT_PLACEHOLDER, VALIDATION_ACCOUNT_ID))
    except json.JSONDecodeError as exc:
        print(f"error: {policy_path} is not valid JSON: {exc}", file=sys.stderr)
        return 1

    if policy.get("Version") != "2012-10-17":
        error(f"Version must be '2012-10-17', got {policy.get('Version')!r}")

    statements = policy.get("Statement")
    if not isinstance(statements, list) or not statements:
        print("error: Statement must be a non-empty list", file=sys.stderr)
        return 1

    seen_sids: set[str] = set()
    for index, statement in enumerate(statements):
        sid = statement.get("Sid")
        if not sid:
            error(f"statement {index}: no Sid — every statement needs a name explaining it")
        elif sid in seen_sids:
            error(f"duplicate Sid {sid!r}")
        else:
            seen_sids.add(sid)
        check_statement(index, statement)

    if full_boundary:
        check_static_contract(statements)
        check_template(template_path)
        check_contentspec(contentspec_path)

    if errors:
        print("participant IAM boundary is not least-privilege:", file=sys.stderr)
        for message in errors:
            print(f"  - {message}", file=sys.stderr)
        return 1

    if full_boundary:
        print(
            f"{policy_path.name}: {len(statements)} static statements and "
            f"{len(STACK_EXPECTED_STATEMENTS)} stack statements validated."
        )
    else:
        print(f"{policy_path.name}: {len(statements)} statements validated.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
