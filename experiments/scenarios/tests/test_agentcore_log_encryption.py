"""Every log group in the AgentCore stack is encrypted with the stack's key.

The key policy admits CloudWatch Logs only for the stack's own log groups, by encryption
context, so a group that names the key without a matching ARN pattern would fail to create.
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path

import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "deploy/templates/eval-skills-agentcore.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)
RESOURCES = TEMPLATE["Resources"]
GROUPS = {k: v for k, v in RESOURCES.items() if v["Type"] == "AWS::Logs::LogGroup"}
CONTEXT = "kms:EncryptionContext:aws:logs:arn"


def resolved(sub: str) -> str:
    """A Sub string with this test's stand-in values for its placeholders."""
    values = {
        "AWS::Partition": "aws",
        "AWS::Region": "us-east-1",
        "AWS::AccountId": "111122223333",
        "WorkshopId": "w1",
        "Gateway.GatewayIdentifier": "agenteats-w1-gateway-abc123",
    }
    return re.sub(r"\$\{([^}]+)\}", lambda m: values[m.group(1)], sub)


def admitted_patterns() -> list[str]:
    statements = RESOURCES["LogsKey"]["Properties"]["KeyPolicy"]["Statement"]
    [logs] = [s for s in statements if s["Principal"].get("Service")]
    return [resolved(p["Sub"]) for p in logs["Condition"]["ArnLike"][CONTEXT]]


def group_arn(group: dict) -> str:
    name = resolved(group["Properties"]["LogGroupName"]["Sub"])
    return f"arn:aws:logs:us-east-1:111122223333:log-group:{name}"


def test_the_stack_has_the_log_groups_this_test_covers() -> None:
    assert {"ExecutorLogGroup", "DiagnosticsLogGroup", "GatewayApplicationLogs"} <= set(GROUPS)
    assert "TransactionSearchLogGroup" in GROUPS


def test_every_log_group_uses_the_stack_key() -> None:
    for name, group in GROUPS.items():
        assert group["Properties"].get("KmsKeyId") == {"GetAtt": "LogsKey.Arn"}, name


def test_the_key_policy_admits_logs_for_every_group_and_nothing_else() -> None:
    patterns = admitted_patterns()
    arns = {name: group_arn(group) for name, group in GROUPS.items()}
    for name, arn in arns.items():
        assert any(fnmatch.fnmatchcase(arn, p) for p in patterns), f"{name} is not admitted"
    for pattern in patterns:
        assert any(fnmatch.fnmatchcase(a, pattern) for a in arns.values()), f"unused {pattern}"
        assert ":log-group:/aws/" in pattern, "scoped to a named log group"
        assert not pattern.endswith(":*") and ":*:" not in pattern, pattern


def test_the_key_policy_does_not_admit_other_workshops_lambda_logs() -> None:
    other = "arn:aws:logs:us-east-1:111122223333:log-group:/aws/lambda/agenteats-w2-executor"
    assert not any(fnmatch.fnmatchcase(other, p) for p in admitted_patterns())


def test_the_key_policy_admits_the_regional_logs_service_principal() -> None:
    statements = RESOURCES["LogsKey"]["Properties"]["KeyPolicy"]["Statement"]
    services = [s["Principal"]["Service"] for s in statements if "Service" in s["Principal"]]
    assert services == [{"Sub": "logs.${AWS::Region}.amazonaws.com"}]
