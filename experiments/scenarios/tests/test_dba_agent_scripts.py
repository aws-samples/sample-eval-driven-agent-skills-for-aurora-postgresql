"""The vendored DBA agent's shell scripts, run for real against stubbed ``aws`` and ``uv``.

Nothing here reaches AWS. Each test puts a stub ``aws`` (and ``uv``) first on PATH; the stub
records every call, including the policy documents passed as ``file://`` arguments, and answers
from a short list of rules. Scripts that write into their own directory run on a copy of the
tree built from the files git sees, so the vendored bytes are never touched.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[3]
AGENT_DIR = ROOT / "agents" / "agenteats-dba-agent"
STAGE_BUILD = ROOT / "experiments" / "hosted-dba-agent" / "stage_build.sh"

ACCOUNT = "111122223333"
REGION = "us-east-1"
CLUSTER_ARN = f"arn:aws:rds:{REGION}:{ACCOUNT}:cluster:agenteats"
SECRET_ARN = f"arn:aws:secretsmanager:{REGION}:{ACCOUNT}:secret:dat432-reader-AbCdEf"
RENDER_ENV = {
    "APG_ACCOUNT_ID": ACCOUNT,
    "APG_REGION": REGION,
    "APG_SECRET_ARN": SECRET_ARN,
    "DATA_API_CLUSTER_ARN": CLUSTER_ARN,
    "RUNTIME_NAME": "agenteats_dba_agent",
}
TEMPLATES = (
    "iam_role_agentcore_execution_permissions.json",
    "iam_role_agentcore_execution_trust.json",
    "iam_role_agentspace_invoke.json",
    "iam_role_agentspace_trust.json",
)

# Actions the execution role holds on every resource: each has no resource-level permissions
# (or, for the two rds:Describe calls, spans the fleet the agent may be asked about) and none
# changes a database, a secret or an IAM principal.
_UNSCOPED_ACTIONS = frozenset(
    {
        "ecr:GetAuthorizationToken",
        "xray:PutTraceSegments",
        "xray:PutTelemetryRecords",
        "xray:GetSamplingRules",
        "xray:GetSamplingTargets",
        "cloudwatch:PutMetricData",
        "cloudwatch:GetMetricData",
        "cloudwatch:ListMetrics",
        "rds:DescribeDBInstances",
        "rds:DescribeDBClusters",
        "logs:DescribeResourcePolicies",
    }
)

# Every action the rendered execution-role policy grants, statement by statement in
# examples/iam_role_agentcore_execution_permissions.json. The test asserts equality, not a
# superset or a verb blocklist, so adding any action there (rds:FailoverDBCluster,
# rds:StopDBCluster, an IAM or Secrets Manager write, anything) fails the test here too, and
# editing this set is a deliberate, reviewable change of its own.
_EXECUTION_ROLE_ACTIONS = frozenset(
    {
        # BedrockModelInvoke
        "bedrock:InvokeModel",
        "bedrock:InvokeModelWithResponseStream",
        # RuntimeEcrToken, RuntimeEcrPull
        "ecr:GetAuthorizationToken",
        "ecr:BatchGetImage",
        "ecr:GetDownloadUrlForLayer",
        # RuntimeCloudWatchLogs
        "logs:CreateLogGroup",
        "logs:CreateLogStream",
        "logs:PutLogEvents",
        "logs:DescribeLogStreams",
        # ObservabilityOtelTracesAndMetrics
        "xray:PutTraceSegments",
        "xray:PutTelemetryRecords",
        "xray:GetSamplingRules",
        "xray:GetSamplingTargets",
        # ObservabilityPutMetricData
        "cloudwatch:PutMetricData",
        # ObservabilityLogGroupsForTraceDelivery, ReadOnlyCloudWatchLogsInsights (shared action)
        "logs:DescribeLogGroups",
        # ObservabilityLogDeliveryResourcePolicy
        "logs:PutResourcePolicy",
        # ObservabilityVendedLogDelivery
        "logs:CreateDelivery",
        "logs:GetDelivery",
        "logs:GetDeliverySource",
        "logs:GetDeliveryDestination",
        "logs:PutDeliverySource",
        "logs:PutDeliveryDestination",
        "bedrock-agentcore:AllowVendedLogDeliveryForResource",
        # ObservabilityDescribeResourcePolicies
        "logs:DescribeResourcePolicies",
        # ReadOnlyRdsDescribe
        "rds:DescribeDBInstances",
        "rds:DescribeDBClusters",
        # ReadOnlyPerformanceInsights
        "pi:GetResourceMetrics",
        "pi:DescribeDimensionKeys",
        "pi:GetDimensionKeyDetails",
        "pi:ListAvailableResourceMetrics",
        # ReadOnlyCloudWatchMetrics
        "cloudwatch:GetMetricData",
        "cloudwatch:ListMetrics",
        # ReadOnlyCloudWatchLogsInsights
        "logs:StartQuery",
        "logs:GetQueryResults",
        "logs:StopQuery",
        # ReadOnlyRdsDataApi
        "rds-data:BeginTransaction",
        "rds-data:ExecuteStatement",
        "rds-data:CommitTransaction",
        "rds-data:RollbackTransaction",
        # ReadSecretForDataApi
        "secretsmanager:GetSecretValue",
    }
)

_STUB = """#!{python}
import json, os, pathlib, sys

tool = pathlib.Path(sys.argv[0]).name
args = sys.argv[1:]
documents = {{}}
for arg in args:
    if arg.startswith("file://"):
        documents[arg] = pathlib.Path(arg[len("file://"):]).read_text()
with open(os.environ["STUB_LOG"], "a") as log:
    log.write(json.dumps({{"tool": tool, "args": args, "documents": documents}}) + "\\n")
if tool == "uv":
    if args[:1] == ["export"]:
        pathlib.Path(args[args.index("-o") + 1]).write_text("boto3==1.43.67\\n")
    sys.exit(0)
for rule in json.loads(os.environ.get("STUB_AWS_RULES", "[]")):
    if args[: len(rule["args"])] == rule["args"] and rule.get("contains", "") in " ".join(args):
        sys.stdout.write(rule.get("stdout", ""))
        sys.exit(rule.get("exit", 0))
sys.stderr.write("stub aws: no rule for " + " ".join(args) + "\\n")
sys.exit(254)
"""


def _bash() -> str:
    bash = shutil.which("bash")
    assert bash is not None, "bash is required to run the vendored scripts"
    return bash


def _stub_env(tmp_path: Path, aws_rules: list[dict[str, Any]]) -> dict[str, str]:
    """A clean environment with stub aws/uv first on PATH; nothing from the caller leaks in."""
    bin_dir = tmp_path / "stub-bin"
    bin_dir.mkdir(exist_ok=True)
    for tool in ("aws", "uv"):
        stub = bin_dir / tool
        stub.write_text(_STUB.format(python=sys.executable))
        stub.chmod(0o755)
    (tmp_path / "tmp").mkdir(exist_ok=True)
    return {
        "PATH": f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '/usr/bin:/bin')}",
        "HOME": str(tmp_path),
        "TMPDIR": str(tmp_path / "tmp"),
        "LANG": "C",
        "STUB_LOG": str(tmp_path / "calls.jsonl"),
        "STUB_AWS_RULES": json.dumps(aws_rules),
    }


def _calls(env: dict[str, str]) -> list[dict[str, Any]]:
    log = Path(env["STUB_LOG"])
    return [json.loads(line) for line in log.read_text().splitlines()] if log.exists() else []


def _run(command: list[str], cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    # S603: argv built from fixed script paths inside this repository.
    return subprocess.run(  # noqa: S603
        command, cwd=cwd, env=env, capture_output=True, text=True, timeout=120, check=False
    )


def _render(template: Path, tmp_path: Path, **overrides: str) -> subprocess.CompletedProcess[str]:
    env = _stub_env(tmp_path, []) | RENDER_ENV | overrides
    env = {key: value for key, value in env.items() if value}
    script = f'set -euo pipefail; source scripts/_iam_helpers.sh; iam_clean_json "{template}"'
    return _run([_bash(), "-c", script], AGENT_DIR, env)


def _rendered(template: str, tmp_path: Path) -> dict[str, Any]:
    result = _render(AGENT_DIR / "examples" / template, tmp_path)
    assert result.returncode == 0, result.stderr
    policy: dict[str, Any] = json.loads(result.stdout)
    return policy


def _statements(policy: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        statement
        | {"Action": _as_list(statement["Action"]), "Resource": _as_list(statement["Resource"])}
        for statement in policy["Statement"]
    ]


def _as_list(value: str | list[str]) -> list[str]:
    return [value] if isinstance(value, str) else value


def _visible_copy(tmp_path: Path) -> Path:
    """Copy the files git sees under the vendored tree, as a deploy from a clean checkout would."""
    listing = subprocess.run(  # noqa: S603 - fixed git argv
        [
            shutil.which("git") or "git",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
        ],
        cwd=AGENT_DIR,
        capture_output=True,
        check=True,
    ).stdout.decode()
    copy = tmp_path / "agent"
    for name in filter(None, listing.split("\0")):
        target = copy / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(AGENT_DIR / name, target)
    return copy


# ======================================================================================
# IAM template rendering (scripts/_iam_helpers.sh).
# ======================================================================================


@pytest.mark.parametrize("template", TEMPLATES)
def test_every_iam_template_renders_to_complete_policy_json(template: str, tmp_path: Path) -> None:
    assert shutil.which("jq"), "jq is required (scripts/setup.sh checks for it)"
    result = _render(AGENT_DIR / "examples" / template, tmp_path)

    assert result.returncode == 0, result.stderr
    assert "${" not in result.stdout
    assert "Comment" not in result.stdout
    assert json.loads(result.stdout)["Version"] == "2012-10-17"


def test_execution_role_policy_is_scoped_to_the_configured_account_and_cluster(
    tmp_path: Path,
) -> None:
    statements = {s["Sid"]: s for s in _statements(_rendered(TEMPLATES[0], tmp_path))}

    assert statements["ReadOnlyRdsDataApi"]["Resource"] == [CLUSTER_ARN]
    assert statements["ReadSecretForDataApi"]["Resource"] == [
        f"arn:aws:secretsmanager:{REGION}:{ACCOUNT}:secret:dat432-reader-??????"
    ]
    assert statements["ObservabilityLogDeliveryResourcePolicy"]["Resource"] == [
        f"arn:aws:logs:{REGION}:{ACCOUNT}:log-group:/aws/bedrock-agentcore/runtimes/"
        "agenteats_dba_agent-*"
    ]
    for resource in statements["ObservabilityVendedLogDelivery"]["Resource"]:
        assert resource.startswith(
            (f"arn:aws:logs:{REGION}:{ACCOUNT}:", f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:")
        )


def test_execution_role_policy_grants_exactly_these_actions(tmp_path: Path) -> None:
    """An allowlist, not a verb blocklist: any action not listed here fails, added or not."""
    granted = {
        action
        for statement in _statements(_rendered(TEMPLATES[0], tmp_path))
        for action in statement["Action"]
    }
    assert granted == _EXECUTION_ROLE_ACTIONS


def test_execution_role_policy_grants_no_unscoped_action_outside_the_allowlist(
    tmp_path: Path,
) -> None:
    for statement in _statements(_rendered(TEMPLATES[0], tmp_path)):
        for action in statement["Action"]:
            if "*" in statement["Resource"]:
                assert action in _UNSCOPED_ACTIONS, f"{action} is granted on every resource"
        for resource in statement["Resource"]:
            assert (
                resource == "*" or f":{ACCOUNT}:" in resource or "::foundation-model/" in resource
            )


def test_agent_space_invoke_role_reaches_only_runtimes_in_the_configured_account(
    tmp_path: Path,
) -> None:
    (statement,) = _statements(_rendered("iam_role_agentspace_invoke.json", tmp_path))

    assert statement["Resource"] == [f"arn:aws:bedrock-agentcore:{REGION}:{ACCOUNT}:runtime/*"]
    assert set(statement["Action"]) == {
        "bedrock-agentcore:GetAgentCard",
        "bedrock-agentcore:InvokeAgentRuntime",
    }


@pytest.mark.parametrize(
    ("overrides", "message"),
    [
        ({"DATA_API_CLUSTER_ARN": ""}, "need DATA_API_CLUSTER_ARN"),
        ({"APG_ACCOUNT_ID": "your-account"}, "not a 12-digit AWS account id"),
        ({"APG_REGION": "us-east-1 extra"}, "APG_REGION="),
        ({"DATA_API_CLUSTER_ARN": "*"}, "is not an RDS cluster ARN"),
        (
            {"DATA_API_CLUSTER_ARN": f"arn:aws:rds:{REGION}:{ACCOUNT}:db:not-a-cluster"},
            "is not an RDS cluster ARN",
        ),
        ({"APG_REGION": "*"}, "must not contain '*'"),
    ],
)
def test_iam_render_stops_on_a_missing_or_malformed_value(
    overrides: dict[str, str], message: str, tmp_path: Path
) -> None:
    result = _render(AGENT_DIR / "examples" / TEMPLATES[0], tmp_path, **overrides)

    assert result.returncode != 0
    assert message in result.stderr
    assert result.stdout == ""


def test_iam_render_stops_on_a_placeholder_it_cannot_fill(tmp_path: Path) -> None:
    template = tmp_path / "policy.json"
    template.write_text('{"Version": "2012-10-17", "Resource": "${SOMETHING_ELSE}"}\n')

    result = _render(template, tmp_path)

    assert result.returncode != 0
    assert "placeholder this script cannot fill" in result.stderr


def test_iam_render_rejects_a_partial_secret_arn_instead_of_truncating_it(tmp_path: Path) -> None:
    """A bare name is not silently truncated as if its last hyphen segment were the random
    suffix Secrets Manager appends: "dat432-reader" must not quietly become "dat432"."""
    result = _render(
        AGENT_DIR / "examples" / TEMPLATES[0], tmp_path, APG_SECRET_ARN="dat432-reader"
    )

    assert result.returncode != 0
    assert "not a complete Secrets Manager ARN" in result.stderr
    assert result.stdout == ""


def test_iam_render_accepts_a_complete_secret_arn_a_real_cluster_arn_and_a_plain_region(
    tmp_path: Path,
) -> None:
    """The accepted forms for all three new checks: RENDER_ENV's ARN has the random suffix,
    DATA_API_CLUSTER_ARN is a real cluster ARN, and APG_REGION carries no '*'."""
    result = _render(AGENT_DIR / "examples" / TEMPLATES[0], tmp_path)

    assert result.returncode == 0, result.stderr
    assert "secret:dat432-reader-??????" in result.stdout
    assert f'"Resource": "{CLUSTER_ARN}"' in result.stdout


def test_iam_render_accepts_an_explicit_secret_name_over_a_partial_arn(tmp_path: Path) -> None:
    """The other accepted form: APG_SECRET_NAME set directly, bypassing ARN parsing."""
    result = _render(
        AGENT_DIR / "examples" / TEMPLATES[0],
        tmp_path,
        APG_SECRET_ARN="dat432-reader",
        APG_SECRET_NAME="dat432-reader",
    )

    assert result.returncode == 0, result.stderr
    assert "secret:dat432-reader-??????" in result.stdout


_ROLE_RULES: list[dict[str, Any]] = [
    {
        "args": ["iam", "get-role"],
        "contains": "--query",
        "stdout": f"arn:aws:iam::{ACCOUNT}:role/r\n",
    },
    {"args": ["iam", "get-role"], "exit": 254},
    {"args": ["iam", "create-role"], "stdout": "{}\n"},
    {"args": ["iam", "get-role-policy"], "exit": 254},
    {"args": ["iam", "put-role-policy"], "stdout": ""},
]


@pytest.mark.parametrize(
    "script",
    ["create_agentcore_execution_role.sh", "create_agentspace_invoke_role.sh"],
)
def test_role_scripts_send_rendered_policies_from_the_example_env_file(
    script: str, tmp_path: Path
) -> None:
    """The example env file carries every variable the templates need; IAM gets finished JSON."""
    env = _stub_env(tmp_path, _ROLE_RULES)

    result = _run(
        [_bash(), f"scripts/{script}", str(AGENT_DIR / "environment.env.example")], AGENT_DIR, env
    )

    assert result.returncode == 0, result.stderr
    sent = {
        c["args"][1]: c for c in _calls(env) if c["args"][1] in ("create-role", "put-role-policy")
    }
    assert set(sent) == {"create-role", "put-role-policy"}
    for call in sent.values():
        (document,) = call["documents"].values()
        assert "${" not in document
        assert f":{ACCOUNT}:" in document or f'"{ACCOUNT}"' in document
        json.loads(document)


def test_role_script_calls_no_iam_mutation_when_a_value_is_missing(tmp_path: Path) -> None:
    env_file = tmp_path / "environment.env"
    example = (AGENT_DIR / "environment.env.example").read_text()
    env_file.write_text(example.replace("export DATA_API_CLUSTER_ARN=", "# removed: "))
    env = _stub_env(tmp_path, _ROLE_RULES)

    result = _run(
        [_bash(), "scripts/create_agentcore_execution_role.sh", str(env_file)], AGENT_DIR, env
    )

    assert result.returncode != 0
    assert "need DATA_API_CLUSTER_ARN" in result.stderr
    assert not [c for c in _calls(env) if c["args"][1] in ("create-role", "put-role-policy")]


# ======================================================================================
# The controller's staging script (experiments/hosted-dba-agent/stage_build.sh).
# ======================================================================================


def _stage_env(tmp_path: Path) -> dict[str, str]:
    return _stub_env(tmp_path, []) | {
        "AWS_REGION": REGION,
        "ACCOUNT_ID": ACCOUNT,
        "APG_SECRET_ARN": SECRET_ARN,
        "EXECUTION_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/execution",
        "AGENTSPACE_INVOKE_ROLE_ARN": f"arn:aws:iam::{ACCOUNT}:role/invoke",
        "AGENTSPACE_ID": "agent-space-placeholder",
        "AURORA_CLUSTER_ARN": CLUSTER_ARN,
    }


def test_stage_build_renders_every_template_for_the_hosted_runtime(tmp_path: Path) -> None:
    out = tmp_path / "stage"

    result = _run([_bash(), str(STAGE_BUILD), str(out)], ROOT, _stage_env(tmp_path))

    assert result.returncode == 0, result.stderr
    for template in TEMPLATES:
        text = (out / "examples" / template).read_text()
        assert "${" not in text, template
    permissions = (out / "examples" / TEMPLATES[0]).read_text()
    assert f'"Resource": "{CLUSTER_ARN}"' in permissions
    assert "runtimes/agenteats_dba_agent-*" in permissions
    env_text = (out / "environment.env").read_text()
    assert 'export RUNTIME_NAME="agenteats_dba_agent"' in env_text
    # register_agentspace_subagent.sh reads APG_ACCOUNT_ID under `set -u` and fails without it.
    assert f'export APG_ACCOUNT_ID="{ACCOUNT}"' in env_text
    staged_skills = sorted(p.name for p in (out / "skills").iterdir())
    assert len(staged_skills) == 3, staged_skills


def test_stage_build_requires_the_cluster_arn(tmp_path: Path) -> None:
    env = _stage_env(tmp_path)
    del env["AURORA_CLUSTER_ARN"]

    result = _run([_bash(), str(STAGE_BUILD), str(tmp_path / "stage")], ROOT, env)

    assert result.returncode != 0
    assert "AURORA_CLUSTER_ARN" in result.stderr
    assert not (tmp_path / "stage").exists()


def test_stage_build_copies_only_files_git_would_publish(tmp_path: Path) -> None:
    """A developer's local, git-ignored deploy state must never enter the staged build context.

    Plants two dummy, already-git-ignored files (an environment.env, which the script also
    regenerates, and an environment.apply.env, which it does not) directly in the vendored tree --
    the only place stage_build.sh's own REPO/BASH_SOURCE resolution can look -- and removes them
    again in `finally`, whether the test passes or fails.
    """
    dummy_env = AGENT_DIR / "environment.env"
    dummy_apply_env = AGENT_DIR / "environment.apply.env"
    assert not dummy_env.exists() and not dummy_apply_env.exists(), (
        "a real environment.env / environment.apply.env should not exist in a clean checkout"
    )
    marker = "DO-NOT-STAGE-local-dev-secret"
    dummy_env.write_text(f"export APG_SECRET_ARN={marker}-a\n")
    dummy_apply_env.write_text(f"export APG_SECRET_ARN={marker}-b\n")
    try:
        published = {
            name
            for name in subprocess.run(  # noqa: S603
                [
                    shutil.which("git") or "git",
                    "ls-files",
                    "-z",
                    "--cached",
                    "--others",
                    "--exclude-standard",
                ],
                cwd=AGENT_DIR,
                capture_output=True,
                check=True,
            )
            .stdout.decode()
            .split("\0")
            if name and name != "PROVENANCE.json"
        }
        out = tmp_path / "stage"

        result = _run([_bash(), str(STAGE_BUILD), str(out)], ROOT, _stage_env(tmp_path))

        assert result.returncode == 0, result.stderr
        for path in out.rglob("*"):
            if not path.is_file() or "skills" in path.relative_to(out).parts:
                continue  # staged from the live-run skill folders, not the vendored agent tree
            if path.name == "environment.env":
                continue  # regenerated by the script itself, not copied from the vendored tree
            rel = path.relative_to(out).as_posix()
            assert rel in published, f"{rel} is not a file git would publish"
        assert marker not in (out / "environment.env").read_text()
    finally:
        dummy_env.unlink(missing_ok=True)
        dummy_apply_env.unlink(missing_ok=True)


# ======================================================================================
# Helper scripts: a single resolved runtime ARN.
# ======================================================================================

# `list-agent-runtimes --output text` applies --query to each page: an account with more than
# one page of runtimes prints a line per page, `None` (or nothing) for pages without a match.
_PAGED = "None\n\n{value}\n"


def test_check_logs_resolves_one_runtime_id_and_reads_none_as_absent(tmp_path: Path) -> None:
    copy = _visible_copy(tmp_path)
    shutil.copy2(copy / "environment.env.example", copy / "environment.env")
    runtime_id = "apg_investigation_agent-AbCdEf1234"
    env = _stub_env(
        tmp_path,
        [
            {
                "args": ["bedrock-agentcore-control", "list-agent-runtimes"],
                "stdout": _PAGED.format(value=runtime_id),
            },
            {"args": ["logs", "describe-log-streams"], "contains": "spans", "stdout": "None\n"},
            {"args": ["logs", "describe-log-groups"], "stdout": "None\n"},
        ],
    )

    result = _run([_bash(), "scripts/check_logs.sh", "environment.env"], copy, env)

    assert result.returncode == 0, result.stderr
    assert f"/aws/bedrock-agentcore/runtimes/{runtime_id}-DEFAULT" in result.stdout
    assert "runtimes/None" not in result.stdout
    assert "no 'spans' stream yet" in result.stdout
    assert "(log group does not exist yet" in result.stdout
