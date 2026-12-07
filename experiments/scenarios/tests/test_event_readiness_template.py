"""The editor template records each box's readiness, and grants only what that needs.

The record (scripts/event_readiness.py) goes to one log group, one stream per instance. The
host role may write only there, and may read only this cluster's PostgreSQL log for the
RAISE WARNING probe. Every recording runs detached and capped, on both paths: after the
sign-in association succeeds, and on any failed setup or sign-in, with its reason.
"""

from __future__ import annotations

import importlib.util
import json
import re
import subprocess
import sys
import textwrap
from pathlib import Path

import pytest
import yaml
from test_agentcore_live_template import TemplateLoader

ROOT = Path(__file__).resolve().parents[3]
# S506: TemplateLoader is a SafeLoader subclass that only maps "!" tags to dicts.
TEMPLATE = yaml.load(
    (ROOT / "deploy/templates/eval-skills-code-editor.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)
RESOURCES = TEMPLATE["Resources"]
SPEC = importlib.util.spec_from_file_location(
    "readiness_script", ROOT / "scripts/event_readiness.py"
)
assert SPEC and SPEC.loader
SCRIPT = importlib.util.module_from_spec(SPEC)
sys.modules.setdefault("readiness_script", SCRIPT)
SPEC.loader.exec_module(SCRIPT)
FILES = RESOURCES["CodeEditorLaunchTemplate"]["Metadata"]["AWS::CloudFormation::Init"]["config"][
    "files"
]
DETACHED = re.compile(r"systemd-run --no-block --collect --property=RuntimeMaxSec=\d+")


def statements() -> dict[str, dict]:
    policies = RESOURCES["InstanceRole"]["Properties"]["Policies"]
    found: dict[str, dict] = {}
    for policy in policies:
        for statement in policy["PolicyDocument"]["Statement"]:
            if isinstance(statement, dict) and "Sid" in statement:
                found[statement["Sid"]] = statement
    return found


def test_the_log_group_is_the_one_the_script_reads():
    group = RESOURCES["ReadinessLogGroup"]
    assert group["Type"] == "AWS::Logs::LogGroup"
    assert group["Properties"]["LogGroupName"] == SCRIPT.LOG_GROUP
    assert group["Properties"]["RetentionInDays"] > 0
    assert group["DeletionPolicy"] == group["UpdateReplacePolicy"] == "Delete"


def test_the_host_writes_only_to_that_group():
    write = statements()["WriteEventReadiness"]
    assert sorted(write["Action"]) == ["logs:CreateLogStream", "logs:PutLogEvents"]
    resource = write["Resource"]["Sub"]
    assert resource.endswith(":log-group:${ReadinessLogGroup}:*")


def test_the_host_reads_only_this_clusters_postgresql_log():
    read = statements()["ReadDatabaseLogForReadiness"]
    assert read["Action"] == "logs:FilterLogEvents"
    pattern, values = read["Resource"]["Sub"]
    assert pattern.endswith(":log-group:/aws/rds/cluster/${ClusterId}/postgresql:*")
    assert values["ClusterId"] == {"Select": [6, {"Split": [":", {"Ref": "DatabaseClusterArn"}]}]}


LIVE_AGENT = yaml.load(
    (ROOT / "deploy/templates/eval-skills-live-agent.yml").read_text(),
    Loader=TemplateLoader,  # noqa: S506
)


def evaluate(value, workshop_id: str):
    """Evaluate the Ref, Split and Join the template builds the Runtime's name with."""
    if not isinstance(value, dict):
        return value
    ((function, argument),) = value.items()
    if function == "Ref":
        assert argument == "WorkshopId"
        return workshop_id
    separator, inner = argument
    if function == "Split":
        return evaluate(inner, workshop_id).split(separator)
    assert function == "Join", function
    parts = evaluate(inner, workshop_id) if isinstance(inner, dict) else inner
    return separator.join(evaluate(part, workshop_id) for part in parts)


# Both callers pass "e" plus the first eight hex digits of the stack UUID; the pattern allows dashes.
@pytest.mark.parametrize(
    ("workshop_id", "expected"),
    [("e1a2b3c4d", "AgentEats_Agent_e1a2b3c4d"), ("e1a2-b3c4", "AgentEats_Agent_e1a2_b3c4")],
)
def test_the_runtime_carries_the_agents_name_and_the_host_may_read_it(workshop_id, expected):
    """GenAI Observability lists the agent by the Runtime's name, and readiness reads it."""
    name = evaluate(
        RESOURCES["LiveAgentStack"]["Properties"]["Parameters"]["RuntimeName"], workshop_id
    )
    assert name == expected
    assert re.fullmatch(LIVE_AGENT["Parameters"]["RuntimeName"]["AllowedPattern"], name)
    pattern, values = statements()["InspectLiveAgentRuntime"]["Resource"]["Sub"]
    suffix = evaluate(values["RuntimeSuffix"], workshop_id)
    assert pattern.replace("${RuntimeSuffix}", suffix).endswith(f":runtime/{name}-*")


def test_the_longest_workshop_id_the_editor_accepts_still_names_a_runtime():
    accepted = TEMPLATE["Parameters"]["WorkshopId"]["AllowedPattern"]
    longest = re.fullmatch(r"\^\[a-z0-9\]\[a-z0-9-\]\{2,(\d+)\}\$", accepted)
    assert longest, accepted
    workshop_id = "e" * (1 + int(longest[1]))
    assert re.fullmatch(accepted, workshop_id)
    name = evaluate(
        RESOURCES["LiveAgentStack"]["Properties"]["Parameters"]["RuntimeName"], workshop_id
    )
    assert re.fullmatch(LIVE_AGENT["Parameters"]["RuntimeName"]["AllowedPattern"], name)


def test_a_failed_setup_records_its_reason_detached():
    helper = FILES["/usr/local/sbin/eval-skills-readiness-failed"]
    assert helper["mode"] == "000700"
    content = helper["content"]
    assert DETACHED.search(content)
    assert '--record --cap 180 --failed "$reason"' in content
    assert "/run/eval-skills-bootstrap-reason" in content
    bootstrap = FILES["/usr/local/sbin/eval-skills-bootstrap"]["content"]["Sub"]
    assert "pathlib.Path('/run/eval-skills-bootstrap-reason').write_text" in bootstrap
    user_data = RESOURCES["CodeEditorLaunchTemplate"]["Properties"]["LaunchTemplateData"][
        "UserData"
    ]["Fn::Base64"]["Sub"]
    hook = user_data.split("fail_bootstrap() {", 1)[1].split("}", 1)[0]
    assert "/usr/local/sbin/eval-skills-readiness-failed || true" in hook


def test_only_the_two_detached_recordings_run_the_readiness_script():
    """No stack gate runs it, so a failed check never fails CloudFormation or a deploy."""
    files = [p for root in ("deploy", "templates") for p in (ROOT / root).rglob("*") if p.is_file()]
    assert len(files) > 7
    calls = [
        (path.name, line.strip())
        for path in sorted(files)
        if path.suffix in {".yml", ".yaml", ".sh", ".py", ".json"}
        for line in path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if "event_readiness" in line and not line.lstrip().startswith("#")
    ]
    assert calls == [
        ("eval-skills-code-editor.yml", "script=/workshop/scripts/event_readiness.py"),
        (
            "eval-skills-code-editor.yml",
            "/workshop/.venv/bin/python /workshop/scripts/event_readiness.py \\",
        ),
    ]


def test_the_sign_in_association_records_both_outcomes():
    script = RESOURCES["WorkshopAuthConfiguration"]["Properties"]["Parameters"]["commands"][0][
        "Sub"
    ][0]
    function = script.split("record_readiness() {", 1)[1].split("}", 1)[0]
    assert DETACHED.search(function)
    assert "/workshop/scripts/event_readiness.py" in function and "--record --cap 180" in function
    assert re.search(r"\n\s+record_readiness\n\s+exit 0\n", script), "no record on success"
    assert re.search(
        r'\n\s*record_readiness --failed "AgentEats sign-in did not become ready"\n\s*exit 1\n',
        script,
    ), "no record on failure"


def test_a_sandbox_probe_failure_is_named_in_the_stack_reason(tmp_path):
    """The bootstrap's own reason code, run on a log ending in the probe's failure line."""
    spec = importlib.util.spec_from_file_location(
        "sandbox_probe", ROOT / "scripts/check-python-sandbox.py"
    )
    assert spec and spec.loader
    probe = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(probe)
    bootstrap = FILES["/usr/local/sbin/eval-skills-bootstrap"]["content"]["Sub"]
    reason_code = textwrap.dedent(bootstrap.split("signal_stack() {", 1)[1])
    reason_code = reason_code.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
    log, reason = tmp_path / "bootstrap.log", tmp_path / "reason"
    reason_code = reason_code.replace("/var/log/eval-skills-bootstrap.log", str(log))
    reason_code = reason_code.replace("/run/eval-skills-bootstrap-reason", str(reason))
    log.write_text(
        "PASS earlier setup line\n"
        f"FAIL valid check and proof import: {probe.MARKER}, sandbox setup is unavailable\n"
        "  launcher: bwrap: Can't mount proc on /proc: Operation not permitted\n"
    )
    signalled = subprocess.run(
        [sys.executable, "-", "FAILURE", "Bootstrap failed near line 9"],
        input=reason_code,
        capture_output=True,
        text=True,
        check=True,
    )
    expected = f"Bootstrap failed near line 9; observed {probe.MARKER}"
    assert json.loads(signalled.stdout)["Reason"] == expected
    assert reason.read_text() == expected
