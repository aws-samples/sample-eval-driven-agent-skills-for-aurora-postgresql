"""The lane helper runs only named lane verbs, and the driver points only at the experiment."""

from __future__ import annotations

import ast
import asyncio
import base64
import hashlib
import hmac
import importlib
import inspect
import itertools
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import types
from datetime import UTC, datetime
from pathlib import Path

import botocore.session
import pytest
from botocore.exceptions import ClientError

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "experiments/managed-evaluation"))
import drive  # noqa: E402
import guards  # noqa: E402
import host_lane  # noqa: E402

ACCOUNT = "123456789012"
RUNTIME_ID = "agenteats_mee-AbC123xyz0"
EXPERIMENT_ARN = f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:runtime/{RUNTIME_ID}"
REHEARSAL_ARN = f"arn:aws:bedrock-agentcore:us-east-1:{ACCOUNT}:runtime/ae_e38425d30-QwErTy1234"
CLUSTER_ARN = f"arn:aws:rds:us-east-1:{ACCOUNT}:cluster:dat432-rehearsal-aurora"
POOL = "us-east-1_AbCdEf123"
RUNTIME_LOGS = f"/aws/bedrock-agentcore/runtimes/{RUNTIME_ID}-DEFAULT"
OUTPUTS = {
    "RuntimeArn": EXPERIMENT_ARN,
    "RuntimeId": RUNTIME_ID,
    "RuntimeLogGroup": RUNTIME_LOGS,
    "UserPoolId": POOL,
    "CognitoIssuer": f"https://cognito-idp.us-east-1.amazonaws.com/{POOL}",
    "CognitoClientId": "client",
}
RESULTS_LOGS = "/aws/bedrock-agentcore/evaluations/results/mee_echo_online-Xy12"
#: A discovery record as ``deploy.py discovery`` leaves it once both resources are ready.
DISCOVERY = {
    "ready": True,
    "evaluator_id": "mee_echo-AbCdE12345",
    "online_config_id": "mee_echo_online-FgHiJ67890",
    "results_log_group": RESULTS_LOGS,
}
INSTANCE = "i-0123456789abcdef0"
OLD_RUN = "midweek-20261003T090000Z-0123abcd"
NEW_RUN = "midweek-20261003T100000Z-89abcdef"
SUBJECT = "0f1e2d3c-4b5a-6978-8796-a5b4c3d2e1f0"
REVISION = "a" * 40
SETTINGS = {
    "EXPECTED_AWS_ACCOUNT_ID": ACCOUNT,
    "PROTECTED_RUNTIME_ID": "ae_e38425d30",
    "MEE_CLUSTER_ARN": CLUSTER_ARN,
    "MEE_SOURCE_REVISION": REVISION,
    "MEE_HOST_INSTANCE_ID": INSTANCE,
}
#: What a lane lifecycle test records; distinct values, so a swapped field shows.
PROVENANCE = {
    "driver_revision": "1" * 40,
    "runtime_source_revision": "2" * 40,
}
#: What ``source_findings`` finds when the checkout and the report are as they should be.
CLEAN = {
    "worktree_clean": True,
    "skill_sha256_match": True,
    "rubric_sha256_match": True,
    "reviewer_sha256_match": True,
}


# --- host_lane: commands --------------------------------------------------------------------


def test_lane_commands_run_one_cli_verb_as_the_participant():
    lines = host_lane.commands("midweek", "start")
    assert lines[0] == "set -eu"
    assert lines[1].startswith("runuser -u participant -- env HOME=/home/participant bash -c ")
    assert "scripts/workshop.py live midweek start" in lines[1]
    assert "scripts/workshop.py status friday --json" in host_lane.commands("friday", None)[1]


@pytest.mark.parametrize(
    ("lab", "verb"),
    [
        ("midweek", "finish"),
        ("midweek", "configure"),
        ("friday", "terminate"),
        ("monday", "start"),
        ("friday", "start; id"),
        ("midweek; id", "start"),
    ],
)
def test_any_other_lane_action_is_refused(lab, verb):
    with pytest.raises(ValueError, match="Not an experiment lane action"):
        host_lane.commands(lab, verb)


def test_the_run_id_pattern_is_the_lanes():
    tree = ast.parse((ROOT / "workshop/live/lane.py").read_text())
    patterns = [
        node.value.args[0].value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and [getattr(target, "id", None) for target in node.targets] == ["RUN_ID"]
    ]
    assert patterns == [host_lane.RUN_ID.pattern]


@pytest.mark.parametrize(
    ("lab", "verb", "expected"),
    [("midweek", "inject", NEW_RUN), ("midweek", "stop", NEW_RUN), ("midweek", "start", "none")],
)
def test_an_expected_run_is_passed_to_the_lane(lab, verb, expected):
    line = host_lane.commands(lab, verb, expected)[1]
    assert f"scripts/workshop.py live {lab} {verb} --expected-run {expected}" in line


@pytest.mark.parametrize(
    ("lab", "verb", "expected"),
    [
        ("midweek", "stop", "friday-20261003T100000Z-89abcdef"),
        ("midweek", "stop", "midweek-x"),
        ("midweek", "stop", NEW_RUN + "; id"),
        ("midweek", "stop", "none; id"),
        ("midweek", "stop", ""),
        ("midweek", None, "none"),
    ],
)
def test_a_malformed_expected_run_is_refused(lab, verb, expected):
    with pytest.raises(ValueError, match="Not an expected midweek run"):
        host_lane.commands(lab, verb, expected)


# --- host_lane: SSM -------------------------------------------------------------------------


class FakeSsm:
    """Scripted invocation outcomes; an outcome that is an exception is raised instead."""

    class exceptions:
        class InvocationDoesNotExist(Exception):
            pass

    def __init__(self, outcomes, after_cancel=()):
        self.outcomes = list(outcomes)
        self.after_cancel = list(after_cancel)
        self.sent = []
        self.cancelled = []
        self.polls = 0

    def send_command(self, **arguments):
        self.sent.append(arguments)
        return {"Command": {"CommandId": f"c-{len(self.sent)}"}}

    def get_command_invocation(self, CommandId, InstanceId):
        self.polls += 1
        assert self.polls < 1000, "polled without a bound"
        queue = self.after_cancel if self.cancelled else self.outcomes
        outcome = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome

    def cancel_command(self, CommandId, InstanceIds):
        self.cancelled.append((CommandId, InstanceIds))
        return {}


@pytest.fixture
def no_sleep(monkeypatch):
    monkeypatch.setattr(host_lane.time, "sleep", lambda seconds: None)


def test_run_returns_output_and_raises_on_failure(no_sleep):
    ok = FakeSsm([{"Status": "InProgress"}, {"Status": "Success", "StandardOutputContent": "done"}])
    assert host_lane.run(ok, "i-1", "midweek", "start", expected_run="none") == "done"
    assert ok.sent[0]["InstanceIds"] == ["i-1"]
    assert ok.sent[0]["DocumentName"] == "AWS-RunShellScript"
    assert "--expected-run none" in ok.sent[0]["Parameters"]["commands"][1]
    failed = FakeSsm(
        [{"Status": "TimedOut", "StatusDetails": "DeliveryTimedOut", "StandardErrorContent": "x"}]
    )
    with pytest.raises(RuntimeError, match=r"TimedOut \(DeliveryTimedOut\): x"):
        host_lane.run(failed, "i-1", "midweek", "inject")
    assert failed.cancelled == []


def test_run_refuses_a_disallowed_verb_before_sending():
    ssm = FakeSsm([])
    with pytest.raises(ValueError, match="Not an experiment lane action"):
        host_lane.run(ssm, "i-1", "midweek", "finish")
    with pytest.raises(ValueError, match="Not an expected midweek run"):
        host_lane.run(ssm, "i-1", "midweek", "stop", expected_run="none; id")
    assert ssm.sent == []


def test_terminal_statuses_are_the_final_values_of_the_ssm_model():
    model = botocore.session.get_session().get_service_model("ssm")
    shape = model.operation_model("GetCommandInvocation").output_shape.members["Status"]
    assert host_lane.TERMINAL == {"Success", "Failed", "Cancelled", "TimedOut"}
    assert host_lane.TERMINAL <= set(shape.enum)
    assert set(shape.enum) - host_lane.TERMINAL == {
        "Pending",
        "InProgress",
        "Delayed",
        "Cancelling",
    }


def test_cancelling_is_not_final(no_sleep):
    ssm = FakeSsm([{"Status": "Cancelling"}, {"Status": "Cancelled", "StatusDetails": "Cancelled"}])
    with pytest.raises(RuntimeError, match="Cancelled"):
        host_lane.run(ssm, "i-1", "midweek", "stop")
    assert ssm.polls == 2


def throttled():
    return ClientError({"Error": {"Code": "ThrottlingException", "Message": "slow"}}, "Get")


@pytest.mark.parametrize("abort", [KeyboardInterrupt, SystemExit, throttled])
def test_an_aborted_command_is_cancelled_and_awaited_before_the_abort_returns(no_sleep, abort):
    error = abort()
    ssm = FakeSsm(
        [{"Status": "InProgress"}, error],
        after_cancel=[{"Status": "InProgress"}, {"Status": "Cancelled"}],
    )
    with pytest.raises(type(error)) as raised:
        host_lane.run(ssm, "i-1", "midweek", "start", expected_run="none")
    assert raised.value is error
    assert ssm.cancelled == [("c-1", ["i-1"])]
    assert ssm.after_cancel == [{"Status": "Cancelled"}]
    assert any("ended Cancelled" in note for note in raised.value.__notes__)


def test_a_command_past_its_deadline_is_cancelled_and_awaited(no_sleep, monkeypatch):
    clock = itertools.count(0, 500)
    monkeypatch.setattr(host_lane.time, "monotonic", lambda: next(clock))
    ssm = FakeSsm([{"Status": "InProgress"}], after_cancel=[{"Status": "Cancelled"}])
    with pytest.raises(TimeoutError, match="did not finish") as raised:
        host_lane.run(ssm, "i-1", "midweek", "start", timeout=10)
    assert ssm.cancelled == [("c-1", ["i-1"])]
    assert any("ended Cancelled" in note for note in raised.value.__notes__)


def test_the_wait_after_cancellation_is_bounded(no_sleep, monkeypatch):
    clock = itertools.count(0, 10)
    monkeypatch.setattr(host_lane.time, "monotonic", lambda: next(clock))
    ssm = FakeSsm([KeyboardInterrupt()], after_cancel=[{"Status": "InProgress"}])
    with pytest.raises(KeyboardInterrupt) as raised:
        host_lane.run(ssm, "i-1", "midweek", "stop", expected_run=NEW_RUN)
    assert ssm.polls <= 3 + host_lane.SETTLE_SECONDS // 10
    assert any("did not end within" in note for note in raised.value.__notes__)


def test_a_failed_cancellation_still_waits_and_keeps_the_abort(no_sleep):
    ssm = FakeSsm([throttled()], after_cancel=[{"Status": "Success"}])

    def refuse(CommandId, InstanceIds):
        ssm.cancelled.append((CommandId, InstanceIds))
        raise throttled()

    ssm.cancel_command = refuse
    with pytest.raises(ClientError) as raised:
        host_lane.run(ssm, "i-1", "midweek", "inject", expected_run=NEW_RUN)
    assert ssm.cancelled == [("c-1", ["i-1"])]
    assert any("ended Success" in note for note in raised.value.__notes__)


# --- host_lane: waiting for the incident ----------------------------------------------------


@pytest.mark.parametrize("state", ["none", "unknown", "finished", "stopped", "expired"])
def test_wait_for_incident_stops_on_every_terminal_state(monkeypatch, no_sleep, state):
    polls = []

    def final_state(ssm, instance, lab):
        polls.append(state)
        assert len(polls) < 3, f"kept polling a {state} run"
        return {"state": state, "run_id": NEW_RUN}

    monkeypatch.setattr(host_lane, "status", final_state)
    with pytest.raises(RuntimeError, match=state):
        host_lane.wait_for_incident(None, "i-1", "midweek", NEW_RUN)


def test_wait_for_incident_returns_the_established_run(monkeypatch, no_sleep):
    states = iter(
        [{"state": "started", "run_id": NEW_RUN}, {"state": "incident", "run_id": NEW_RUN}]
    )
    monkeypatch.setattr(host_lane, "status", lambda ssm, instance, lab: next(states))
    assert host_lane.wait_for_incident(None, "i-1", "midweek", NEW_RUN)["run_id"] == NEW_RUN


@pytest.mark.parametrize("current", [OLD_RUN, None])
def test_wait_for_incident_refuses_another_run(monkeypatch, no_sleep, current):
    status = {"state": "incident", "run_id": current}
    monkeypatch.setattr(host_lane, "status", lambda ssm, instance, lab: status)
    with pytest.raises(RuntimeError, match=f"not {NEW_RUN}"):
        host_lane.wait_for_incident(None, "i-1", "midweek", NEW_RUN)


def test_wait_for_incident_times_out(monkeypatch, no_sleep):
    clock = iter([0, 0, 5, 20])
    monkeypatch.setattr(host_lane.time, "monotonic", lambda: next(clock))
    status = {"state": "started", "run_id": NEW_RUN}
    monkeypatch.setattr(host_lane, "status", lambda ssm, instance, lab: status)
    with pytest.raises(TimeoutError, match="no established incident"):
        host_lane.wait_for_incident(None, "i-1", "midweek", NEW_RUN, timeout=10)


# --- drive: settings and targets ------------------------------------------------------------


def test_secret_hash_is_cognitos_hmac():
    expected = base64.b64encode(
        hmac.new(b"secret", b"userclient", hashlib.sha256).digest()
    ).decode()
    assert drive.secret_hash("user", "client", "secret") == expected


def test_the_second_backend_uses_its_own_store_and_the_experiment_runtime(monkeypatch):
    monkeypatch.setenv("MEE_CLUSTER_ARN", CLUSTER_ARN)
    monkeypatch.setenv("MEE_SOURCE_REVISION", "a" * 40)
    env = drive.backend_environment(OUTPUTS, "secret")
    assert env["WORKSHOP_AGENTCORE_RUNTIME_ARN"] == EXPERIMENT_ARN
    assert env["AGENTEATS_COMPARISON_DIR"].endswith(".local/managed-evaluation/comparisons")
    assert env["WORKSHOP_COMPARISON_PAIR_CONCURRENCY"] == "1"


def test_every_lab_has_a_reference_skill():
    assert set(drive.SKILLS) == set(host_lane.LABS)
    assert all(path.is_file() for path in drive.SKILLS.values())


def test_the_incident_summary_keeps_identity_digests_and_provenance_only():
    job = {
        "id": "r-1",
        "report": {
            "live": {"first_arm": "skill", "lane_run_id": NEW_RUN},
            "rows": [
                {
                    "id": "pair-1-baseline",
                    "arm": "baseline",
                    "status": "COMPLETED",
                    "session_id": "s-1",
                    "trace_id": "t" * 32,
                    "answer": "SECRET ANSWER",
                    "reviews": ["SECRET REVIEW"],
                    "answer_sha256": "d" * 64,
                }
            ],
        },
    }
    state = {"state_after_comparison": {"state": "incident", "run_id": NEW_RUN}}
    recorded = {**PROVENANCE, **CLEAN, **state}
    summary = drive.incident_summary("midweek", NEW_RUN, job, recorded, [])
    assert summary["rows"][0]["session_id"] == "s-1"
    assert summary["first_arm"] == "skill"
    assert "SECRET" not in str(summary)
    assert {key: summary[key] for key in recorded} == recorded
    assert summary["refusals"] == []


def test_the_runtime_must_be_the_experiments_and_not_the_rehearsals():
    drive.require_experiment_runtime(EXPERIMENT_ARN, "ae_e38425d30", ACCOUNT)
    with pytest.raises(guards.TargetMismatch, match="not an experiment resource name"):
        drive.require_experiment_runtime(REHEARSAL_ARN, "unrelated-id", ACCOUNT)
    protected = EXPERIMENT_ARN.replace("agenteats_mee", "agenteats_mee_ae_e38425d30")
    with pytest.raises(guards.TargetMismatch, match="protected"):
        drive.require_experiment_runtime(protected, "ae_e38425d30", ACCOUNT)
    with pytest.raises(guards.TargetMismatch, match="PROTECTED_RUNTIME_ID"):
        drive.require_experiment_runtime(EXPERIMENT_ARN, "", ACCOUNT)
    with pytest.raises(guards.TargetMismatch, match="not the expected"):
        drive.require_experiment_runtime(EXPERIMENT_ARN, "ae_e38425d30", "210987654321")
    elsewhere = EXPERIMENT_ARN.replace("us-east-1", "us-west-2")
    with pytest.raises(guards.TargetMismatch, match="Runtime region"):
        drive.require_experiment_runtime(elsewhere, "ae_e38425d30", ACCOUNT)


def test_the_outputs_name_the_experiment_runtime_and_its_own_pool():
    drive.require_outputs(OUTPUTS, "ae_e38425d30", ACCOUNT)
    other_pool = {**OUTPUTS, "CognitoIssuer": OUTPUTS["CognitoIssuer"][:-1] + "4"}
    with pytest.raises(guards.TargetMismatch, match="CognitoIssuer"):
        drive.require_outputs(other_pool, "ae_e38425d30", ACCOUNT)
    other_region = {**OUTPUTS, "CognitoIssuer": OUTPUTS["CognitoIssuer"].replace("east", "west")}
    with pytest.raises(guards.TargetMismatch, match="CognitoIssuer"):
        drive.require_outputs(other_region, "ae_e38425d30", ACCOUNT)
    rehearsal = {**OUTPUTS, "RuntimeArn": REHEARSAL_ARN}
    with pytest.raises(guards.TargetMismatch, match="protected"):
        drive.require_outputs(rehearsal, "ae_e38425d30", ACCOUNT)


def test_complete_settings_are_returned():
    settings = drive.required_settings(SETTINGS)
    assert settings == {
        "account": ACCOUNT,
        "protected": "ae_e38425d30",
        "cluster": CLUSTER_ARN,
        "revision": "a" * 40,
        "instance": INSTANCE,
    }


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("EXPECTED_AWS_ACCOUNT_ID", None),
        ("EXPECTED_AWS_ACCOUNT_ID", "12345678901"),
        ("PROTECTED_RUNTIME_ID", None),
        ("PROTECTED_RUNTIME_ID", "ae_e38"),
        ("MEE_CLUSTER_ARN", None),
        ("MEE_CLUSTER_ARN", CLUSTER_ARN.replace("us-east-1", "us-west-2")),
        ("MEE_CLUSTER_ARN", CLUSTER_ARN.replace(ACCOUNT, "210987654321")),
        ("MEE_CLUSTER_ARN", CLUSTER_ARN.replace(":cluster:", ":db:")),
        ("MEE_SOURCE_REVISION", None),
        ("MEE_SOURCE_REVISION", "a" * 39),
        ("MEE_HOST_INSTANCE_ID", None),
        ("MEE_HOST_INSTANCE_ID", "i-xyz12345"),
        ("MEE_HOST_INSTANCE_ID", INSTANCE + "; id"),
    ],
)
def test_a_missing_or_malformed_setting_is_refused(name, value):
    settings = {key: item for key, item in SETTINGS.items() if key != name}
    if value is not None:
        settings[name] = value
    with pytest.raises(guards.TargetMismatch, match=name):
        drive.required_settings(settings)


# --- drive: the source the driver runs and the Runtime runs --------------------------------


def git_in(root, *arguments):
    """Run git in a test checkout, ignoring the machine's global and system configuration."""
    environment = {**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
    identity = ["-c", "user.name=Test", "-c", "user.email=test@example.invalid"]
    return subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
        [shutil.which("git") or "git", *identity, *arguments],
        cwd=root,
        env=environment,
        capture_output=True,
        text=True,
        check=True,
    ).stdout


@pytest.fixture
def checkout(tmp_path):
    """A committed checkout with one file under each source path and one elsewhere."""
    root = tmp_path / "checkout"
    for name in [*(f"{path}/module.py" for path in drive.SOURCE_PATHS), "docs/notes.md"]:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text("original\n")
    (root / ".gitignore").write_text("__pycache__/\n")
    git_in(root, "init", "-q")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "base")
    return root, git_in(root, "rev-parse", "HEAD").strip()


def test_a_clean_checkout_at_the_revision_is_the_drivers(checkout):
    root, head = checkout
    assert drive.require_source(head, root) == head


def test_a_checkout_at_another_revision_is_refused(checkout):
    root, _ = checkout
    with pytest.raises(guards.TargetMismatch, match="MEE_SOURCE_REVISION"):
        drive.require_source("b" * 40, root)


def change_file(root, path, change):
    target = root / path / "module.py"
    if change == "modified":
        target.write_text("changed\n")
    elif change == "staged":
        target.write_text("changed\n")
        git_in(root, "add", str(target))
    elif change == "deleted":
        target.unlink()
    elif change == "untracked":
        (root / path / "extra.py").write_text("new\n")
    else:
        (root / path / "new" / "deeper").mkdir(parents=True)
        (root / path / "new" / "deeper" / "extra.py").write_text("new\n")


@pytest.mark.parametrize("path", drive.SOURCE_PATHS)
@pytest.mark.parametrize(
    "change", ["modified", "staged", "deleted", "untracked", "untracked-nested"]
)
def test_any_change_under_a_source_path_is_refused(checkout, path, change):
    root, head = checkout
    change_file(root, path, change)
    with pytest.raises(guards.TargetMismatch, match="uncommitted or untracked"):
        drive.require_source(head, root)


def test_untracked_files_are_found_whatever_show_untracked_files_says(checkout, monkeypatch):
    root, head = checkout
    git_in(root, "config", "status.showUntrackedFiles", "no")
    change_file(root, "labs", "untracked")
    with pytest.raises(guards.TargetMismatch, match="uncommitted or untracked"):
        drive.require_source(head, root)


def test_changes_elsewhere_and_ignored_files_are_allowed(checkout):
    root, head = checkout
    (root / "docs/notes.md").write_text("changed\n")
    (root / "my-work").mkdir()
    (root / "my-work/worksheet.md").write_text("draft\n")
    (root / "backend/__pycache__").mkdir()
    (root / "backend/__pycache__/module.cpython-313.pyc").write_bytes(b"\0")
    (root / "docs/native.so").write_bytes(b"\0")
    assert drive.require_source(head, root) == head


@pytest.mark.parametrize("flag", ["--assume-unchanged", "--skip-worktree"])
@pytest.mark.parametrize("path", ["backend", "experiments/managed-evaluation"])
def test_a_changed_file_git_is_told_to_hide_is_refused(checkout, flag, path):
    root, head = checkout
    git_in(root, "update-index", flag, f"{path}/module.py")
    change_file(root, path, "modified")
    assert git_in(root, "status", "--porcelain") == ""
    with pytest.raises(guards.TargetMismatch, match="assume-unchanged or skip-worktree") as raised:
        drive.require_source(head, root)
    assert f"{path}/module.py" in str(raised.value)


def test_a_hidden_bit_outside_the_source_paths_is_allowed(checkout):
    root, head = checkout
    git_in(root, "update-index", "--assume-unchanged", "docs/notes.md")
    assert drive.require_source(head, root) == head


@pytest.mark.parametrize("name", ["judging.cpython-313-darwin.so", "judging.abi3.so", "x.pyd"])
@pytest.mark.parametrize("path", drive.SOURCE_PATHS)
def test_an_extension_module_under_a_source_path_is_refused_even_when_ignored(checkout, path, name):
    root, head = checkout
    (root / ".gitignore").write_text("__pycache__/\n*.so\n*.pyd\n")
    git_in(root, "commit", "-q", "-am", "ignore extensions")
    head = git_in(root, "rev-parse", "HEAD").strip()
    (root / path / "deep").mkdir()
    (root / path / "deep" / name).write_bytes(b"\0")
    assert git_in(root, "status", "--porcelain") == ""
    with pytest.raises(guards.TargetMismatch, match="extension modules") as raised:
        drive.require_source(head, root)
    assert f"{path}/deep/{name}" in str(raised.value)


# --- drive: what the checkout and the report show after the comparison --------------------


@pytest.fixture
def judged(tmp_path):
    """A clean checkout holding Midweek's skill and rubric and the locked reviewer.

    Returns its root, HEAD, a report digesting both files as the backend does, and a
    ``VerifiedReviewer`` for its own reviewer and lock.
    """
    root = tmp_path / "judged"
    for path in (drive.SKILLS["midweek"], drive.RUBRICS["midweek"], ROOT / drive.REVIEWER):
        relative = path.relative_to(ROOT)
        (root / relative).parent.mkdir(parents=True, exist_ok=True)
        (root / relative).write_bytes(path.read_bytes())
    pinned = hashlib.sha256((ROOT / drive.REVIEWER).read_bytes()).hexdigest()
    (root / drive.LOCK).write_text(json.dumps({"artifacts": {drive.REVIEWER: pinned}}))
    git_in(root, "init", "-q")
    git_in(root, "add", "-A")
    git_in(root, "commit", "-q", "-m", "base")
    report = {
        "skill_sha256": hashlib.sha256(drive.SKILLS["midweek"].read_text().encode()).hexdigest(),
        "rubric_sha256": hashlib.sha256(drive.RUBRICS["midweek"].read_text().encode()).hexdigest(),
    }
    head = git_in(root, "rev-parse", "HEAD").strip()
    return root, head, report, drive.VerifiedReviewer(root)


def test_a_clean_checkout_and_a_matching_report_pass_every_check(judged):
    root, head, report, reviewer = judged
    assert drive.source_findings(head, "midweek", report, reviewer, root) == (CLEAN, [])


def test_a_checkout_changed_during_the_comparison_is_found_unclean(judged):
    root, head, report, reviewer = judged
    (root / "workshop/skill-study/review.py").write_text("changed\n")
    findings, refusals = drive.source_findings(head, "midweek", report, reviewer, root)
    assert findings == {**CLEAN, "worktree_clean": False}
    assert len(refusals) == 1 and "uncommitted or untracked" in refusals[0]


def test_a_checkout_moved_to_another_commit_during_the_comparison_is_found_unclean(judged):
    root, head, report, reviewer = judged
    git_in(root, "commit", "-q", "--allow-empty", "-m", "later")
    findings, refusals = drive.source_findings(head, "midweek", report, reviewer, root)
    assert findings["worktree_clean"] is False and "MEE_SOURCE_REVISION" in refusals[0]


@pytest.mark.parametrize("name", ["skill", "rubric"])
def test_a_report_digest_that_is_not_the_files_at_head_is_refused(judged, name):
    root, head, report, reviewer = judged
    report = {**report, f"{name}_sha256": "0" * 64}
    findings, refusals = drive.source_findings(head, "midweek", report, reviewer, root)
    assert findings == {**CLEAN, f"{name}_sha256_match": False}
    assert len(refusals) == 1 and f"{name}_sha256" in refusals[0]


def test_a_refused_reviewer_load_is_found(judged):
    root, head, report, reviewer = judged
    reviewer.refused = True
    findings, refusals = drive.source_findings(head, "midweek", report, reviewer, root)
    assert findings == {**CLEAN, "reviewer_sha256_match": False}
    assert len(refusals) == 1 and drive.LOCK in refusals[0]


@pytest.mark.parametrize("lab", host_lane.LABS)
def test_the_digests_at_head_are_the_ones_the_backend_reports(lab):
    live = importlib.import_module("workshop_backend.live_comparison")
    assert drive.RUBRICS[lab] == live.PACK / live.CASE_RUBRICS.get(
        live.CASES[lab], f"{lab}-rubric.json"
    )
    for path, text in (
        (drive.SKILLS[lab], drive.SKILLS[lab].read_text()),
        (drive.RUBRICS[lab], live.rubric_text(lab)),
    ):
        relative = path.relative_to(ROOT).as_posix()
        assert drive.head_digest(ROOT, "HEAD", relative) == live.digest(text)


def test_the_reviewer_is_the_one_the_backend_loads():
    live = importlib.import_module("workshop_backend.live_comparison")
    assert live.PACK / "review.py" == ROOT / drive.REVIEWER


# --- drive: the reviewer the judges load ----------------------------------------------------


def test_the_locked_reviewer_loads_from_its_own_bytes():
    reviewer = drive.VerifiedReviewer()
    module = reviewer()
    assert module.__file__ == str(ROOT / drive.REVIEWER)
    assert module.GRADES == {"PASS", "PARTIAL", "FAIL", "NOT_ASSESSABLE"}
    assert reviewer.refused is False


def test_a_reviewer_that_is_not_the_locked_one_is_refused_and_remembered(judged):
    root, _, _, reviewer = judged
    (root / drive.REVIEWER).write_text("GRADES = {'PASS'}\n")
    with pytest.raises(guards.TargetMismatch, match="restore it"):
        reviewer()
    assert reviewer.refused is True


@pytest.mark.parametrize(
    "lock", ["{not json", "[]", json.dumps({"artifacts": {}}), json.dumps({"other": 1}), None]
)
def test_a_lock_that_pins_no_reviewer_digest_is_refused(tmp_path, lock):
    if lock is not None:
        (tmp_path / drive.LOCK).parent.mkdir(parents=True)
        (tmp_path / drive.LOCK).write_text(lock)
    with pytest.raises(guards.TargetMismatch, match="pins no SHA-256"):
        drive.VerifiedReviewer(tmp_path)


def test_every_judge_call_of_the_real_backend_loads_the_reviewer_through_the_lock(monkeypatch):
    live = importlib.import_module("workshop_backend.live_comparison")
    reviewer = drive.VerifiedReviewer()
    monkeypatch.setattr(live, "read_reviewer", reviewer)
    service = live.LiveComparisons(lane_runs=lambda lab: None)
    sent = []

    def converse(**request):
        sent.append(request)
        raise RuntimeError("no Bedrock in this test")

    service.bedrock = types.SimpleNamespace(converse=converse)
    rubric = json.loads(drive.RUBRICS["midweek"].read_text())
    row = {"answer": "An answer.", "invocation": {"observations": []}}
    try:
        with pytest.raises(RuntimeError, match="no Bedrock"):
            service.review(rubric, row, live.judging.JUDGES[0])
        assert len(sent) == 1
        reviewer.pinned = "0" * 64
        with pytest.raises(guards.TargetMismatch, match="restore it"):
            service.review(rubric, row, live.judging.JUDGES[0])
        assert len(sent) == 1 and reviewer.refused
    finally:
        service.judge_pool.shutdown(wait=False)


class FakeControl:
    """``bedrock-agentcore-control`` as the driver reads the Runtime and the evaluation.

    ``evaluator`` and ``config`` change the evaluator's and the online configuration's Get
    responses; either may instead be an exception, which that read raises.
    """

    def __init__(self, log=None, evaluator=None, config=None, **changes):
        self.log = [] if log is None else log
        self.calls = []
        self.runtime = {
            "agentRuntimeArn": EXPERIMENT_ARN,
            "agentRuntimeId": RUNTIME_ID,
            "status": "READY",
            "environmentVariables": {"WORKSHOP_SOURCE_REVISION": REVISION, "APG_APPLY": "0"},
        } | changes
        self.evaluator = (
            evaluator
            if isinstance(evaluator, Exception)
            else {
                "evaluatorId": DISCOVERY["evaluator_id"],
                "status": "ACTIVE",
            }
            | (evaluator or {})
        )
        self.config = (
            config
            if isinstance(config, Exception)
            else {
                "onlineEvaluationConfigId": DISCOVERY["online_config_id"],
                "status": "ACTIVE",
                "executionStatus": "ENABLED",
                "outputConfig": {"cloudWatchConfig": {"logGroupName": RESULTS_LOGS}},
                "rule": {"samplingConfig": {"samplingPercentage": 100.0}},
                "evaluators": [{"evaluatorId": DISCOVERY["evaluator_id"]}],
                "dataSourceConfig": {
                    "cloudWatchLogs": {
                        "logGroupNames": [RUNTIME_LOGS, "aws/spans"],
                        "serviceNames": ["agenteats_mee.DEFAULT"],
                    }
                },
            }
            | (config or {})
        )

    def get_agent_runtime(self, agentRuntimeId):
        self.log.append("control.get_agent_runtime")
        self.calls.append(agentRuntimeId)
        return self.runtime

    def get_evaluator(self, evaluatorId):
        self.log.append("control.get_evaluator")
        self.calls.append(evaluatorId)
        if isinstance(self.evaluator, Exception):
            raise self.evaluator
        return self.evaluator

    def get_online_evaluation_config(self, onlineEvaluationConfigId):
        self.log.append("control.get_online_evaluation_config")
        self.calls.append(onlineEvaluationConfigId)
        if isinstance(self.config, Exception):
            raise self.config
        return self.config


def test_the_runtime_is_read_once_and_its_revision_returned():
    control = FakeControl()
    assert drive.require_runtime_revision(control, OUTPUTS, REVISION) == REVISION
    assert control.calls == [RUNTIME_ID]


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"status": "UPDATING"}, "not READY"),
        ({"status": "CREATE_FAILED"}, "not READY"),
        ({"environmentVariables": {"WORKSHOP_SOURCE_REVISION": "b" * 40}}, "SOURCE_REVISION"),
        ({"environmentVariables": {"APG_APPLY": "0"}}, "SOURCE_REVISION"),
        ({"environmentVariables": None}, "SOURCE_REVISION"),
        ({"agentRuntimeArn": REHEARSAL_ARN}, "Runtime read"),
    ],
)
def test_a_runtime_that_is_not_ready_at_the_revision_is_refused(changes, message):
    with pytest.raises(guards.TargetMismatch, match=message):
        drive.require_runtime_revision(FakeControl(**changes), OUTPUTS, REVISION)


@pytest.mark.parametrize(
    "runtime_id", [None, "agenteats_mee-Other12345", "ae_e38425d30-QwErTy1234"]
)
def test_a_runtime_id_that_is_not_the_arns_is_refused_before_the_read(runtime_id):
    outputs = {key: value for key, value in OUTPUTS.items() if key != "RuntimeId"}
    if runtime_id is not None:
        outputs["RuntimeId"] = runtime_id
    control = FakeControl()
    with pytest.raises(guards.TargetMismatch, match="RuntimeId"):
        drive.require_runtime_revision(control, outputs, REVISION)
    assert control.calls == []


# --- drive: the evaluator and online configuration are live --------------------------------


def not_found(operation):
    error = {"Error": {"Code": "ResourceNotFoundException", "Message": "gone"}}
    return ClientError(error, operation)


def test_the_live_evaluation_is_read_once_each_by_the_recorded_ids():
    control = FakeControl()
    drive.require_evaluation_live(control, DISCOVERY, OUTPUTS)
    assert control.calls == [DISCOVERY["evaluator_id"], DISCOVERY["online_config_id"]]
    assert control.log == ["control.get_evaluator", "control.get_online_evaluation_config"]


def test_a_configuration_whose_get_names_no_results_log_group_is_allowed():
    without = FakeControl()
    del without.config["outputConfig"]
    drive.require_evaluation_live(without, DISCOVERY, OUTPUTS)


def test_the_optional_get_evaluator_field_and_log_group_order_are_not_required():
    control = FakeControl()
    del control.config["evaluators"]
    control.config["dataSourceConfig"]["cloudWatchLogs"]["logGroupNames"].reverse()
    control.config["rule"]["filters"] = []
    drive.require_evaluation_live(control, DISCOVERY, OUTPUTS)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("serviceNames", ["other-runtime.DEFAULT"], "services"),
        ("serviceNames", [], "services"),
        ("serviceNames", ["agenteats_mee.DEFAULT", "other-runtime.DEFAULT"], "services"),
        ("logGroupNames", [RUNTIME_LOGS], "log groups"),
        ("logGroupNames", [RUNTIME_LOGS, "aws/spans", "/another-runtime"], "log groups"),
    ],
)
def test_source_drift_is_refused_even_when_the_runtime_group_is_included(field, value, message):
    control = FakeControl()
    control.config["dataSourceConfig"]["cloudWatchLogs"][field] = value
    with pytest.raises(guards.TargetMismatch, match=message):
        drive.require_evaluation_live(control, DISCOVERY, OUTPUTS)


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"rule": {"samplingConfig": {"samplingPercentage": 1.0}}}, "sampling percentage"),
        ({"rule": {}}, "sampling percentage"),
        (
            {
                "rule": {
                    "samplingConfig": {"samplingPercentage": 100.0},
                    "filters": [{"key": "session.id", "operator": "Equals", "value": "one"}],
                }
            },
            "filters",
        ),
        ({"evaluators": [{"evaluatorId": "other-evaluator"}]}, "evaluators"),
        ({"evaluators": []}, "evaluators"),
        (
            {
                "evaluators": [
                    {"evaluatorId": DISCOVERY["evaluator_id"]},
                    {"evaluatorId": "other-evaluator"},
                ]
            },
            "evaluators",
        ),
    ],
)
def test_rule_or_evaluator_drift_is_refused(changes, message):
    with pytest.raises(guards.TargetMismatch, match=message):
        drive.require_evaluation_live(FakeControl(config=changes), DISCOVERY, OUTPUTS)


@pytest.mark.parametrize(
    ("control", "message"),
    [
        (FakeControl(evaluator={"status": "CREATING"}), "'CREATING', not ACTIVE"),
        (FakeControl(evaluator={"status": "DELETING"}), "'DELETING', not ACTIVE"),
        (FakeControl(evaluator=not_found("GetEvaluator")), "GetEvaluator found no echo"),
        (FakeControl(config={"status": "UPDATING"}), "'UPDATING', not ACTIVE"),
        (FakeControl(config={"executionStatus": "DISABLED"}), "'DISABLED', not ENABLED"),
        (FakeControl(config={"executionStatus": None}), "None, not ENABLED"),
        (
            FakeControl(config=not_found("GetOnlineEvaluationConfig")),
            "GetOnlineEvaluationConfig found no online configuration",
        ),
        (
            FakeControl(config={"outputConfig": {"cloudWatchConfig": {"logGroupName": "/x"}}}),
            "writes results to '/x'",
        ),
        (
            FakeControl(config={"dataSourceConfig": {"cloudWatchLogs": {"logGroupNames": []}}}),
            "not the experiment Runtime's log group",
        ),
        (FakeControl(config={"dataSourceConfig": {}}), "not the experiment Runtime's log group"),
    ],
    ids=[
        "evaluator-creating",
        "evaluator-deleting",
        "evaluator-gone",
        "config-updating",
        "config-disabled",
        "config-no-execution-status",
        "config-gone",
        "other-results-group",
        "runtime-group-not-read",
        "no-data-source",
    ],
)
def test_an_evaluation_that_would_not_observe_the_incident_is_refused(control, message):
    with pytest.raises(guards.TargetMismatch, match=message) as raised:
        drive.require_evaluation_live(control, DISCOVERY, OUTPUTS)
    assert "deploy.py discovery" in str(raised.value) or "quarantine/" in str(raised.value)


def test_a_disabled_configuration_says_how_the_halt_procedure_left_it():
    control = FakeControl(config={"executionStatus": "DISABLED"})
    with pytest.raises(guards.TargetMismatch, match="HALT procedure disables it") as raised:
        drive.require_evaluation_live(control, DISCOVERY, OUTPUTS)
    assert "executionStatus=ENABLED" in str(raised.value)


@pytest.mark.parametrize("key", ["evaluator_id", "online_config_id"])
def test_a_record_without_an_id_is_refused_before_its_read(key):
    record = {name: value for name, value in DISCOVERY.items() if name != key}
    control = FakeControl()
    with pytest.raises(guards.TargetMismatch, match=f"records no {key}"):
        drive.require_evaluation_live(control, record, OUTPUTS)
    assert key == "online_config_id" or control.calls == []


@pytest.mark.parametrize(
    "group", [None, "/aws/bedrock-agentcore/runtimes/agenteats_mee-Other12345-DEFAULT", "aws/spans"]
)
def test_outputs_that_name_another_runtime_log_group_are_refused_before_any_read(group):
    outputs = {key: value for key, value in OUTPUTS.items() if key != "RuntimeLogGroup"}
    if group is not None:
        outputs["RuntimeLogGroup"] = group
    control = FakeControl()
    with pytest.raises(guards.TargetMismatch, match="RuntimeLogGroup"):
        drive.require_evaluation_live(control, DISCOVERY, outputs)
    assert control.calls == []


def test_any_other_read_error_is_raised_as_it_is():
    throttled_read = ClientError({"Error": {"Code": "ThrottlingException"}}, "GetEvaluator")
    with pytest.raises(ClientError, match="ThrottlingException"):
        drive.require_evaluation_live(FakeControl(evaluator=throttled_read), DISCOVERY, OUTPUTS)


class FakeEc2:
    def __init__(self, state="running", vpc="vpc-rehearsal", missing=False, count=1):
        self.state, self.vpc, self.missing, self.count = state, vpc, missing, count
        self.calls = []

    def describe_instances(self, InstanceIds):
        self.calls.append(InstanceIds)
        if self.missing:
            error = {"Error": {"Code": "InvalidInstanceID.NotFound", "Message": "no"}}
            raise ClientError(error, "DescribeInstances")
        instance = {"InstanceId": InstanceIds[0], "State": {"Name": self.state}, "VpcId": self.vpc}
        return {"Reservations": [{"Instances": [instance] * self.count}]}


class FakeRds:
    def __init__(self, arn=CLUSTER_ARN):
        self.arn = arn
        self.calls = []

    def describe_db_clusters(self, DBClusterIdentifier):
        self.calls.append(DBClusterIdentifier)
        return {"DBClusters": [{"DBClusterArn": self.arn, "DBSubnetGroup": "rehearsal-subnets"}]}

    def describe_db_subnet_groups(self, DBSubnetGroupName):
        assert DBSubnetGroupName == "rehearsal-subnets"
        return {
            "DBSubnetGroups": [{"DBSubnetGroupName": DBSubnetGroupName, "VpcId": "vpc-rehearsal"}]
        }


def test_the_lane_host_is_a_running_instance_in_the_clusters_vpc():
    ec2, rds = FakeEc2(), FakeRds()
    drive.require_lane_host(ec2, rds, INSTANCE, CLUSTER_ARN)
    assert ec2.calls == [[INSTANCE]]
    assert rds.calls == [CLUSTER_ARN]


@pytest.mark.parametrize(
    ("ec2", "rds", "message"),
    [
        (FakeEc2(vpc="vpc-elsewhere"), FakeRds(), "Lane host VPC"),
        (FakeEc2(state="stopped"), FakeRds(), "stopped, not running"),
        (FakeEc2(missing=True), FakeRds(), "does not exist"),
        (FakeEc2(count=2), FakeRds(), "exactly one instance"),
        (FakeEc2(), FakeRds(arn=CLUSTER_ARN + "-other"), "exactly one cluster"),
    ],
)
def test_any_other_lane_host_is_refused(ec2, rds, message):
    with pytest.raises(guards.TargetMismatch, match=message):
        drive.require_lane_host(ec2, rds, INSTANCE, CLUSTER_ARN)


def test_a_malformed_instance_id_is_refused_before_any_call():
    ec2, rds = FakeEc2(), FakeRds()
    with pytest.raises(guards.TargetMismatch, match="MEE_HOST_INSTANCE_ID"):
        drive.require_lane_host(ec2, rds, "i-0123; id", CLUSTER_ARN)
    assert ec2.calls == [] and rds.calls == []


# --- drive: the run-ID-bound lane lifecycle -------------------------------------------------


FOREIGN_RUN = "midweek-20261003T100005Z-deadbeef"
#: ``FakeLane``'s report names whatever the backend's resolver answered.
RESOLVED = object()
CHANGED = (
    "start Failed (Failed): ValueError: The live run changed. Inspect the current run before "
    "requesting another action."
)
BUSY = "stop Failed (Failed): ValueError: Another live command is running. Let it finish."
START_LINES = {
    "midweek": "Live Aurora traffic started: {run}. Private properties contain credentials.",
    "friday": "Live Friday traffic started: {run}. Red Hook Wings and the control restaurant.",
    "superbowl": "Live Sunday traffic started: {run} (compound).",
}


class Clock:
    """A fake clock: ``pause`` advances ``monotonic`` and records the sleeps."""

    def __init__(self):
        self.now, self.sleeps = 0.0, []

    def pause(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def clock(monkeypatch):
    fake = Clock()
    monkeypatch.setattr(drive, "pause", fake.pause)
    monkeypatch.setattr(drive, "monotonic", lambda: fake.now)
    monkeypatch.setattr(drive, "utcnow", lambda: datetime(2026, 10, 3, 9, 59, 30, 700, tzinfo=UTC))
    return fake


class FakeLane:
    """The host's lane: one current run, its state and the lane's own expected-run guard."""

    def __init__(
        self,
        monkeypatch,
        current=None,
        state="none",
        start="create",
        fail_on=None,
        interloper=None,
        stop_errors=(),
        report_run=RESOLVED,
    ):
        self.current, self.state = current, state
        self.start, self.fail_on = start, fail_on
        self.interloper, self.stop_errors = interloper, list(stop_errors)
        self.actions = []
        self.established = drive.EstablishedRun("midweek")
        #: What the backend's resolver answered at each lane step and at the comparison.
        self.resolved = []
        self.report_run = report_run
        monkeypatch.setattr(host_lane, "status", self.status)
        monkeypatch.setattr(host_lane, "run", self.run)
        monkeypatch.setattr(host_lane, "wait_for_incident", self.wait)

    def status(self, ssm, instance, lab):
        self.actions.append(("status",))
        seen = {"state": self.state, "run_id": self.current}
        if self.interloper and len([a for a in self.actions if a == ("status",)]) == 1:
            self.current, self.state = self.interloper, "incident"
        return seen

    def run(self, ssm, instance, lab, verb, *, timeout=900, expected_run=None):
        self.actions.append((verb, expected_run))
        self.resolved.append((verb, self.established("midweek")))
        if expected_run != (self.current or "none"):
            raise RuntimeError(CHANGED)
        if verb == "start" and self.start != "refused":
            self.current, self.state = NEW_RUN, "started"
        if verb == "stop":
            if self.stop_errors:
                raise RuntimeError(self.stop_errors.pop(0))
            self.state = "stopped"
        if verb == self.fail_on or (verb == "start" and self.start != "create"):
            raise RuntimeError(f"{verb} failed")
        return START_LINES[lab].format(run=NEW_RUN) if verb == "start" else ""

    def wait(self, ssm, instance, lab, run_id, timeout=900):
        self.actions.append(("wait", run_id))
        self.resolved.append(("wait", self.established("midweek")))
        if self.fail_on == "wait":
            raise TimeoutError("no incident")
        self.state = "incident"
        return {"state": "incident", "run_id": run_id}

    def compare(self):
        """The backend's comparison: its report names the run its resolver gives at start."""
        self.actions.append(("compare",))
        resolved = self.established("midweek")
        self.resolved.append(("compare", resolved))
        if self.fail_on == "compare":
            raise RuntimeError("compare failed")
        reported = resolved if self.report_run is RESOLVED else self.report_run
        return {
            "id": "r-1",
            "status": "COMPLETE",
            "report": {"live": {"first_arm": "skill", "lane_run_id": reported}, "rows": []},
        }


def clean(report):
    """``verify`` for a checkout and a report that pass every check."""
    return dict(CLEAN), []


def incident(lane, tmp_path, gate=None, *, compare=None, verify=clean):
    return drive.run_incident(
        None,
        INSTANCE,
        "midweek",
        compare or lane.compare,
        tmp_path,
        established=lane.established,
        provenance=PROVENANCE,
        verify=verify,
        gate=gate or drive.SignalGate(),
    )


def records(folder):
    return [json.loads(line) for line in (folder / "incidents.jsonl").read_text().splitlines()]


def test_the_new_run_is_the_printed_one_and_is_stopped_after_a_comparison(
    monkeypatch, tmp_path, clock
):
    lane = FakeLane(monkeypatch)
    summary, job = incident(lane, tmp_path)
    assert lane.actions == [
        ("status",),
        ("start", "none"),
        ("inject", NEW_RUN),
        ("wait", NEW_RUN),
        ("compare",),
        ("status",),
        ("stop", NEW_RUN),
    ]
    assert summary["lane_run_id"] == NEW_RUN
    assert summary["report_lane_run_id"] == NEW_RUN
    assert summary["lane_run_id_match"] is True
    assert summary["state_after_comparison"] == {"state": "incident", "run_id": NEW_RUN}
    assert {key: summary[key] for key in PROVENANCE} == PROVENANCE
    assert {key: summary[key] for key in CLEAN} == CLEAN
    assert summary["refusals"] == []
    assert (summary["lane_stopped"], summary["lane_stop_error"]) == (True, None)
    assert job["status"] == "COMPLETE"
    log = tmp_path / "incidents.jsonl"
    assert records(tmp_path) == [summary]
    assert log.stat().st_mode & 0o777 == 0o600
    assert not (tmp_path / "ownership.jsonl").exists()


def test_the_summary_is_recorded_only_after_the_stop(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch)
    original, seen = lane.run, []

    def run(ssm, instance, lab, verb, **kwargs):
        if verb == "stop":
            seen.append((tmp_path / "incidents.jsonl").exists())
        return original(ssm, instance, lab, verb, **kwargs)

    monkeypatch.setattr(host_lane, "run", run)
    incident(lane, tmp_path)
    assert seen == [False]
    assert records(tmp_path)[0]["lane_stopped"] is True


def raised_text(error):
    """An exception's message and its notes, as the traceback prints them."""
    return "\n".join([str(error), *getattr(error, "__notes__", [])])


@pytest.mark.parametrize(
    ("after", "state", "stopped"),
    [
        ({"state": "expired"}, {"state": "expired", "run_id": NEW_RUN}, True),
        ({"state": "stopped"}, {"state": "stopped", "run_id": NEW_RUN}, True),
        ({"current": FOREIGN_RUN}, {"state": "incident", "run_id": FOREIGN_RUN}, False),
        ({"current": None, "state": "none"}, {"state": "none", "run_id": None}, False),
    ],
    ids=["expired", "stopped", "another-run", "no-run"],
)
def test_a_run_that_is_not_still_the_incident_after_the_comparison_is_refused(
    monkeypatch, tmp_path, clock, after, state, stopped
):
    lane = FakeLane(monkeypatch)

    def compare():
        job = lane.compare()
        lane.current = after.get("current", lane.current)
        lane.state = after.get("state", lane.state)
        return job

    with pytest.raises(RuntimeError) as raised:
        incident(lane, tmp_path, compare=compare)
    [record] = records(tmp_path)
    assert record["state_after_comparison"] == state
    assert record["lane_run_id_match"] is True and len(record["refusals"]) == 1
    assert record["lane_stopped"] is stopped
    assert f"not {NEW_RUN} in state incident" in raised_text(raised.value)


def test_an_unreadable_state_after_the_comparison_is_recorded_and_refused(
    monkeypatch, tmp_path, clock
):
    lane = FakeLane(monkeypatch)
    status = lane.status

    def failing(ssm, instance, lab):
        if ("compare",) in lane.actions:
            lane.actions.append(("status",))
            raise RuntimeError("status Failed (Failed): throttled")
        return status(ssm, instance, lab)

    monkeypatch.setattr(host_lane, "status", failing)
    with pytest.raises(RuntimeError, match="in state incident"):
        incident(lane, tmp_path)
    [record] = records(tmp_path)
    assert record["state_after_comparison"] == {
        "state": None,
        "run_id": None,
        "error": "status Failed (Failed): throttled",
    }
    assert lane.actions[-3:] == [("status",), ("status",), ("stop", NEW_RUN)]


def test_a_failed_check_after_the_comparison_is_recorded_stopped_and_refused(
    monkeypatch, tmp_path, clock
):
    lane = FakeLane(monkeypatch)

    def unclean(report):
        assert report["live"]["lane_run_id"] == NEW_RUN
        return {**CLEAN, "worktree_clean": False}, ["After the comparison: 1 uncommitted"]

    with pytest.raises(RuntimeError, match="After the comparison: 1 uncommitted"):
        incident(lane, tmp_path, verify=unclean)
    [record] = records(tmp_path)
    assert record["worktree_clean"] is False
    assert record["refusals"] == ["After the comparison: 1 uncommitted"]
    assert record["lane_stopped"] is True
    assert lane.actions[-1] == ("stop", NEW_RUN)


def test_a_stop_that_fails_after_a_comparison_is_recorded_with_its_failure(
    monkeypatch, tmp_path, clock
):
    lane = FakeLane(monkeypatch, report_run=FOREIGN_RUN, stop_errors=["boom", "boom"])
    with pytest.raises(RuntimeError, match=f"Could not stop midweek run {NEW_RUN}") as raised:
        incident(lane, tmp_path)
    [record] = records(tmp_path)
    assert record["lane_stopped"] is False
    assert "by hand" in record["lane_stop_error"]
    assert any("names lane run" in note for note in raised.value.__notes__)


def test_a_failed_record_never_hides_a_failed_stop(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, stop_errors=["boom", "boom"])
    monkeypatch.setattr(drive, "append_summary", failing_append)
    with pytest.raises(RuntimeError, match="by hand") as raised:
        incident(lane, tmp_path)
    assert any("Recording incidents.jsonl failed: disk full" in n for n in raised.value.__notes__)


def test_a_failed_record_after_a_clean_stop_is_raised(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch)
    monkeypatch.setattr(drive, "append_summary", failing_append)
    with pytest.raises(OSError, match="disk full"):
        incident(lane, tmp_path)
    assert lane.state == "stopped"


def failing_append(summary, folder):
    raise OSError("disk full")


@pytest.mark.parametrize("state", ["stopped", "expired", "finished"])
def test_a_run_starts_over_an_ended_run_and_stops_only_its_own(monkeypatch, tmp_path, clock, state):
    lane = FakeLane(monkeypatch, current=OLD_RUN, state=state)
    incident(lane, tmp_path)
    assert lane.actions[1] == ("start", OLD_RUN)
    assert [action for action in lane.actions if action[0] == "stop"] == [("stop", NEW_RUN)]


@pytest.mark.parametrize("failing", ["inject", "wait", "compare"])
def test_the_new_run_is_stopped_when_a_step_after_start_fails(
    monkeypatch, tmp_path, clock, failing
):
    lane = FakeLane(monkeypatch, fail_on=failing)
    with pytest.raises((RuntimeError, TimeoutError)):
        incident(lane, tmp_path)
    assert lane.actions[-1] == ("stop", NEW_RUN)
    assert ("status",) not in lane.actions[1:]
    assert not (tmp_path / "incidents.jsonl").exists()


def test_an_interloper_before_start_is_never_stopped(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, current=OLD_RUN, state="stopped", interloper=FOREIGN_RUN)
    with pytest.raises(RuntimeError, match="The live run changed"):
        incident(lane, tmp_path)
    assert lane.actions == [("status",), ("start", OLD_RUN)]
    assert clock.sleeps == []


def test_a_refusal_to_start_without_a_current_run_stops_nothing(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, state="none", interloper=FOREIGN_RUN)
    with pytest.raises(RuntimeError, match="The live run changed"):
        incident(lane, tmp_path)
    assert [action for action in lane.actions if action[0] == "stop"] == []


def test_a_start_that_fails_after_creating_a_run_stops_that_run_and_records_the_inference(
    monkeypatch, tmp_path, clock
):
    lane = FakeLane(monkeypatch, current=OLD_RUN, state="stopped", start="create-then-fail")
    with pytest.raises(RuntimeError, match="start failed"):
        incident(lane, tmp_path)
    assert lane.actions == [
        ("status",),
        ("start", OLD_RUN),
        ("status",),
        ("status",),
        ("stop", NEW_RUN),
    ]
    assert clock.sleeps == [drive.INFER_WAIT]
    record = json.loads((tmp_path / "ownership.jsonl").read_text())
    assert record == {"lab": "midweek", "lane_run_id": NEW_RUN, "ownership": "inferred"}


def failing_ownership_write(monkeypatch):
    real = drive.append_jsonl

    def append(record, folder, name):
        if name == "ownership.jsonl":
            raise OSError("disk full")
        real(record, folder, name)

    monkeypatch.setattr(drive, "append_jsonl", append)


def test_a_failed_ownership_write_still_stops_the_inferred_run(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, current=OLD_RUN, state="stopped", start="create-then-fail")
    failing_ownership_write(monkeypatch)
    with pytest.raises(RuntimeError, match="start failed") as raised:
        incident(lane, tmp_path)
    assert lane.actions[-1] == ("stop", NEW_RUN)
    assert "disk full" in " ".join(raised.value.__notes__)


def test_a_failed_ownership_write_is_noted_on_a_failed_stop(monkeypatch, tmp_path):
    failing_ownership_write(monkeypatch)
    monkeypatch.setattr(drive, "inferred_run", lambda *args: NEW_RUN)
    stopped = []

    def failing_stop(ssm, instance, lab, run_id):
        stopped.append(run_id)
        raise RuntimeError("stop failed")

    monkeypatch.setattr(drive, "stop_owned", failing_stop)
    claim = drive.Ownership(requested_at=datetime.now(UTC), attempted=True)
    with pytest.raises(RuntimeError, match="stop failed") as raised:
        drive.release(None, INSTANCE, "midweek", OLD_RUN, claim, folder=tmp_path)
    assert stopped == [NEW_RUN] and "disk full" in " ".join(raised.value.__notes__)


def test_a_start_that_fails_without_creating_a_run_stops_nothing(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, current=OLD_RUN, state="stopped", start="refused")
    with pytest.raises(RuntimeError, match="start failed"):
        incident(lane, tmp_path)
    assert lane.actions == [("status",), ("start", OLD_RUN), ("status",), ("status",)]
    assert not (tmp_path / "ownership.jsonl").exists()


def test_an_inferred_run_older_than_the_start_request_is_not_stopped(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, current=OLD_RUN, state="stopped", start="create-then-fail")
    monkeypatch.setattr(drive, "utcnow", lambda: datetime(2026, 10, 3, 10, 0, 1, tzinfo=UTC))
    with pytest.raises(RuntimeError, match="start failed"):
        incident(lane, tmp_path)
    assert [action for action in lane.actions if action[0] == "stop"] == []


def test_an_inferred_run_must_be_stable_across_both_reads(monkeypatch, clock):
    reads = iter([{"run_id": FOREIGN_RUN}, {"run_id": NEW_RUN}])
    monkeypatch.setattr(host_lane, "status", lambda *args: next(reads))
    since = datetime(2026, 10, 3, 9, 59, tzinfo=UTC)
    assert drive.inferred_run(None, INSTANCE, "midweek", OLD_RUN, since) is None


def test_an_unchanged_run_is_never_inferred_to_be_new(monkeypatch, clock):
    monkeypatch.setattr(host_lane, "status", lambda *args: {"run_id": OLD_RUN})
    since = datetime(2026, 10, 3, 8, 0, tzinfo=UTC)
    assert drive.inferred_run(None, INSTANCE, "midweek", OLD_RUN, since) is None


def test_the_read_before_a_stop_is_retried_once(monkeypatch, clock):
    calls = []

    def flaky(ssm, instance, lab):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("throttled")
        return {"run_id": NEW_RUN}

    monkeypatch.setattr(host_lane, "status", flaky)
    assert drive.read_status(None, INSTANCE, "midweek") == {"run_id": NEW_RUN}
    monkeypatch.setattr(host_lane, "status", lambda *args: (_ for _ in ()).throw(OSError("x")))
    with pytest.raises(OSError):
        drive.read_status(None, INSTANCE, "midweek")


@pytest.mark.parametrize("lab", host_lane.LABS)
def test_each_labs_start_output_names_its_run_once(lab):
    run = f"{lab}-20261003T100000Z-89abcdef"
    assert drive.started_run(lab, START_LINES[lab].format(run=run) + "\n") == run


@pytest.mark.parametrize(
    ("lab", "needle"),
    [
        ("midweek", 'f"Live Aurora traffic started: {run}.'),
        ("friday", 'f"Live Friday traffic started: {self.run_id}.'),
        ("superbowl", 'f"Live Sunday traffic started: {run_id} ('),
    ],
)
def test_the_pinned_start_formats_are_the_lanes(lab, needle):
    source = (ROOT / f"workshop/live/{lab}_runtime.py").read_text()
    assert needle in source
    assert START_LINES[lab].split("{run}")[0] in needle


@pytest.mark.parametrize(
    "stdout",
    [
        "",
        "started",
        f"midweek started {OLD_RUN} then {NEW_RUN}",
        "friday-20261003T100000Z-89abcdef",
    ],
)
def test_a_start_output_without_exactly_one_run_of_the_lab_is_refused(stdout):
    with pytest.raises(RuntimeError, match="not exactly one"):
        drive.started_run("midweek", stdout)


def test_the_same_run_printed_twice_is_one_run():
    assert drive.started_run("midweek", f"{NEW_RUN} again {NEW_RUN}") == NEW_RUN


def test_an_unparsable_start_output_falls_back_to_inference(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch)
    original = lane.run

    def silent(ssm, instance, lab, verb, **kwargs):
        out = original(ssm, instance, lab, verb, **kwargs)
        return "" if verb == "start" else out

    monkeypatch.setattr(host_lane, "run", silent)
    with pytest.raises(RuntimeError, match="not exactly one"):
        incident(lane, tmp_path)
    assert lane.actions[-1] == ("stop", NEW_RUN)
    assert (tmp_path / "ownership.jsonl").exists()


def test_the_lane_messages_are_the_ones_matched():
    source = (ROOT / "workshop/live/lane.py").read_text()
    assert drive.RUN_CHANGED in source
    assert drive.LOCK_BUSY in source


def test_a_stop_refused_by_a_surviving_command_is_retried_with_backoff(
    monkeypatch, tmp_path, clock
):
    lane = FakeLane(monkeypatch, stop_errors=[BUSY, BUSY, BUSY])
    incident(lane, tmp_path)
    assert [a for a in lane.actions if a[0] == "stop"] == [("stop", NEW_RUN)] * 4
    assert clock.sleeps == [5, 10, 20]


def test_a_stop_that_stays_refused_names_the_run_after_two_minutes(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, stop_errors=[BUSY] * 50)
    with pytest.raises(RuntimeError, match=NEW_RUN) as raised:
        incident(lane, tmp_path)
    assert "by hand" in str(raised.value)
    assert drive.STOP_BUSY_SECONDS - 30 <= clock.now <= drive.STOP_BUSY_SECONDS


def test_another_stop_failure_is_retried_once_and_then_names_the_run(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, stop_errors=["boom", "boom"])
    with pytest.raises(RuntimeError, match=NEW_RUN):
        incident(lane, tmp_path)
    assert [a for a in lane.actions if a[0] == "stop"] == [("stop", NEW_RUN)] * 2
    assert clock.sleeps == []
    lane = FakeLane(monkeypatch, stop_errors=["boom"])
    incident(lane, tmp_path)
    assert [a for a in lane.actions if a[0] == "stop"] == [("stop", NEW_RUN)] * 2


def test_a_cleanup_error_never_replaces_the_original_exception(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, fail_on="compare", stop_errors=["boom", "boom"])
    with pytest.raises(RuntimeError, match="compare failed") as raised:
        incident(lane, tmp_path)
    assert any(NEW_RUN in note for note in raised.value.__notes__)


def test_the_backend_names_the_run_only_while_its_incident_is_established(
    monkeypatch, tmp_path, clock
):
    lane = FakeLane(monkeypatch)
    incident(lane, tmp_path)
    assert lane.resolved == [
        ("start", None),
        ("inject", None),
        ("wait", None),
        ("compare", NEW_RUN),
        ("stop", None),
    ]


def test_the_established_run_is_named_for_its_own_lab_only():
    established = drive.EstablishedRun("midweek")
    assert established("midweek") is None
    established.run_id = NEW_RUN
    assert established("midweek") == NEW_RUN
    assert established("friday") is None


@pytest.mark.parametrize("reported", [None, FOREIGN_RUN])
def test_a_report_that_names_another_run_is_recorded_and_refused(
    monkeypatch, tmp_path, clock, reported
):
    lane = FakeLane(monkeypatch, report_run=reported)
    with pytest.raises(RuntimeError, match="names lane run") as raised:
        incident(lane, tmp_path)
    assert NEW_RUN in str(raised.value)
    record = json.loads((tmp_path / "incidents.jsonl").read_text())
    assert (record["lane_run_id"], record["report_lane_run_id"]) == (NEW_RUN, reported)
    assert record["lane_run_id_match"] is False
    assert lane.actions[-1] == ("stop", NEW_RUN)


def test_the_real_backend_reports_the_run_the_driver_established(monkeypatch, tmp_path, clock):
    live = importlib.import_module("workshop_backend.live_comparison")
    auth = importlib.import_module("workshop_backend.agentcore_auth")
    monkeypatch.setenv("WORKSHOP_AGENTCORE_RUNTIME_ARN", EXPERIMENT_ARN)
    monkeypatch.setenv("AURORA_CLUSTER_ARN", CLUSTER_ARN)
    (tmp_path / "comparisons").mkdir()
    monkeypatch.setenv("AGENTEATS_COMPARISON_DIR", str(tmp_path / "comparisons"))
    monkeypatch.setattr(live, "access_subject", lambda *args: SUBJECT)
    monkeypatch.setattr(auth, "access_subject", lambda *args: SUBJECT)
    lane = FakeLane(monkeypatch)
    service = live.LiveComparisons(lane_runs=lane.established)
    service.ready = True
    service.participant = tmp_path / "operator-workspace"

    async def unreachable(*args):
        raise RuntimeError("no Runtime in this test")

    async def stopped(session_id, token):
        return "STOPPED"

    service.invoke, service.stop_session = unreachable, stopped
    tokens = {"AccessToken": "access", "RefreshToken": "refresh"}
    with asyncio.Runner() as runner:
        try:
            summary, job = drive.run_incident(
                None,
                INSTANCE,
                "midweek",
                lambda: runner.run(drive.compare(service, "midweek", tokens, OUTPUTS)),
                tmp_path,
                established=lane.established,
                provenance=PROVENANCE,
                verify=clean,
                gate=drive.SignalGate(),
            )
        finally:
            runner.run(service.close())
    assert job["report"]["live"]["lane_run_id"] == NEW_RUN == summary["lane_run_id"]
    assert summary["lane_run_id_match"] is True


def signalling_stop(monkeypatch, lane, *numbers):
    """Deliver ``numbers`` to this process while the lane's ``stop`` runs; record it finishing."""
    original, finished = lane.run, []

    def run(ssm, instance, lab, verb, **kwargs):
        if verb == "stop":
            for number in numbers:
                os.kill(os.getpid(), number)
                time.sleep(0.01)
        out = original(ssm, instance, lab, verb, **kwargs)
        finished.append(verb)
        return out

    monkeypatch.setattr(host_lane, "run", run)
    return finished


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP, signal.SIGINT])
def test_a_signal_during_the_cleanup_stop_is_deferred_until_the_stop_ends(
    monkeypatch, tmp_path, clock, number
):
    lane = FakeLane(monkeypatch)
    finished = signalling_stop(monkeypatch, lane, number, signal.SIGTERM)
    with pytest.raises(BaseException) as raised, drive.SignalGate() as gate:
        incident(lane, tmp_path, gate)
    assert type(raised.value) is SystemExit, f"left as {type(raised.value).__name__}"
    assert finished[-1] == "stop"
    assert lane.state == "stopped"
    assert raised.value.code == 128 + number
    assert records(tmp_path)[0]["lane_stopped"] is True


def test_a_signal_during_a_retried_stop_lets_every_retry_run(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch, stop_errors=[BUSY, BUSY])
    finished = signalling_stop(monkeypatch, lane, signal.SIGTERM)
    with pytest.raises(SystemExit) as raised, drive.SignalGate() as gate:
        incident(lane, tmp_path, gate)
    assert [a for a in lane.actions if a[0] == "stop"] == [("stop", NEW_RUN)] * 3
    assert finished == ["start", "inject", "stop"]
    assert raised.value.code == 128 + signal.SIGTERM


def test_the_requested_exit_status_wins_over_the_failure_the_cleanup_followed(
    monkeypatch, tmp_path, clock, capsys
):
    lane = FakeLane(monkeypatch, fail_on="compare")
    finished = signalling_stop(monkeypatch, lane, signal.SIGTERM, signal.SIGINT)
    with pytest.raises(BaseException) as raised, drive.SignalGate() as gate:
        incident(lane, tmp_path, gate)
    assert type(raised.value) is SystemExit, f"left as {type(raised.value).__name__}"
    assert raised.value.code == 128 + signal.SIGTERM
    assert finished[-1] == "stop" and lane.state == "stopped"
    original = raised.value.__cause__
    assert isinstance(original, RuntimeError) and str(original) == "compare failed"
    printed = capsys.readouterr().err
    assert "RuntimeError: compare failed" in printed
    assert f"SIGTERM arrived; the driver exits with {128 + signal.SIGTERM}" in printed


def test_a_failed_cleanup_under_a_signal_is_printed_before_the_signals_exit(
    monkeypatch, tmp_path, clock, capsys
):
    lane = FakeLane(monkeypatch, stop_errors=["boom", "boom"])
    signalling_stop(monkeypatch, lane, signal.SIGHUP)
    with pytest.raises(SystemExit) as raised, drive.SignalGate() as gate:
        incident(lane, tmp_path, gate)
    assert [a for a in lane.actions if a[0] == "stop"] == [("stop", NEW_RUN)] * 2
    assert raised.value.code == 128 + signal.SIGHUP
    printed = capsys.readouterr().err
    assert f"Could not stop midweek run {NEW_RUN}" in printed and "by hand" in printed
    assert "SIGHUP arrived" in printed


def test_a_signal_that_interrupts_the_incident_exits_after_a_stop_later_signals_cannot_cut(
    monkeypatch, tmp_path, clock, capsys
):
    lane = FakeLane(monkeypatch)
    compare = lane.compare

    def interrupted():
        compare()
        os.kill(os.getpid(), signal.SIGTERM)
        time.sleep(5)

    finished = signalling_stop(monkeypatch, lane, signal.SIGTERM, signal.SIGINT)
    with pytest.raises(SystemExit) as raised, drive.SignalGate() as gate:
        incident(lane, tmp_path, gate, compare=interrupted)
    assert finished[-1] == "stop" and lane.state == "stopped"
    assert raised.value.code == 128 + signal.SIGTERM
    assert capsys.readouterr().err == ""


def test_a_first_sigint_interrupts_and_later_signals_wait(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch)
    compare = lane.compare

    def interrupted():
        compare()
        os.kill(os.getpid(), signal.SIGINT)
        time.sleep(5)

    finished = signalling_stop(monkeypatch, lane, signal.SIGTERM)
    with pytest.raises(BaseException) as raised, drive.SignalGate() as gate:
        incident(lane, tmp_path, gate, compare=interrupted)
    assert type(raised.value) is SystemExit and raised.value.code == 128 + signal.SIGINT
    assert isinstance(raised.value.__cause__, KeyboardInterrupt)
    assert finished[-1] == "stop" and lane.state == "stopped"


def run_with_signal_at(monkeypatch, tmp_path, fail_on, line=None):
    """Run an incident under an installed gate, delivering SIGTERM when ``line`` first runs.

    ``line`` is a line of ``run_incident``; with None nothing is delivered, and the lines
    that ran are returned instead, in order.
    """
    code, seen = drive.run_incident.__code__, []

    def local(frame, event, arg):
        if event != "line" or frame.f_lineno in seen:
            return local
        seen.append(frame.f_lineno)
        if frame.f_lineno == line:
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.01)
        return local

    lane, raised = FakeLane(monkeypatch, fail_on=fail_on), None
    folder = tmp_path / str(line)
    try:
        with drive.SignalGate() as gate:
            sys.settrace(lambda frame, event, arg: local if frame.f_code is code else None)
            try:
                incident(lane, folder, gate)
            finally:
                sys.settrace(None)
    except BaseException as error:
        raised = error
    return lane, raised, seen, folder


@pytest.mark.parametrize("fail_on", [None, "compare"])
def test_a_sigterm_at_any_line_of_the_incident_never_skips_the_stop(
    monkeypatch, tmp_path, clock, fail_on
):
    _, _, lines, _ = run_with_signal_at(monkeypatch, tmp_path, fail_on)
    assert len(lines) > 10
    skipped, statuses = [], set()
    for line in lines:
        lane, raised, _, _ = run_with_signal_at(monkeypatch, tmp_path, fail_on, line)
        started = any(action[0] == "start" for action in lane.actions)
        if started and lane.state != "stopped":
            skipped.append(line)
        statuses.add((type(raised).__name__, getattr(raised, "code", None)))
    assert skipped == [], f"a SIGTERM at these lines of run_incident skipped the stop: {skipped}"
    assert statuses == {("SystemExit", 128 + signal.SIGTERM)}


def test_a_sigterm_after_the_summary_still_records_it_once_the_run_is_stopped(
    monkeypatch, tmp_path, clock
):
    source, first = inspect.getsourcelines(drive.run_incident)
    line = first + next(i for i, text in enumerate(source) if "gate.deferring = True" in text)
    lane, raised, _, folder = run_with_signal_at(monkeypatch, tmp_path, None, line)
    assert isinstance(raised, SystemExit) and lane.state == "stopped"
    [record] = records(folder)
    assert record["lane_stopped"] is True and record["refusals"] == []


def test_the_gate_restores_the_handlers_and_keeps_an_inherited_ignore(monkeypatch, tmp_path, clock):
    lane = FakeLane(monkeypatch)
    original, seen = lane.run, {}

    def watch(ssm, instance, lab, verb, **kwargs):
        if verb == "stop":
            seen.update({number: signal.getsignal(number) for number in drive.GATED_SIGNALS})
            os.kill(os.getpid(), signal.SIGHUP)
            time.sleep(0.01)
        return original(ssm, instance, lab, verb, **kwargs)

    monkeypatch.setattr(host_lane, "run", watch)
    marker = lambda number, frame: None  # noqa: E731
    wanted = {signal.SIGTERM: marker, signal.SIGHUP: signal.SIG_IGN, signal.SIGINT: marker}
    previous = {number: signal.signal(number, handler) for number, handler in wanted.items()}
    try:
        with drive.SignalGate() as gate:
            summary, _ = incident(lane, tmp_path, gate)
        after = {number: signal.getsignal(number) for number in wanted}
    finally:
        for number, handler in previous.items():
            signal.signal(number, handler)
    assert summary["lane_run_id"] == NEW_RUN
    assert seen[signal.SIGHUP] is signal.SIG_IGN
    assert seen[signal.SIGTERM] == gate.handle == seen[signal.SIGINT]
    assert gate.received is None
    assert after == wanted


DRIVER_SCRIPT = """
import os, signal, sys, time, types
from pathlib import Path

sys.path.insert(0, {here!r})
import drive, host_lane

state = Path({state!r})
drive.STATE = state
drive.boto3 = types.SimpleNamespace(Session=lambda: None)


def run(ssm, instance, lab, verb, *, timeout=900, expected_run=None):
    if verb == "start":
        return "Live Aurora traffic started: {run}."
    if verb == "stop":
        os.kill(os.getpid(), signal.SIGTERM)
        os.kill(os.getpid(), signal.SIGHUP)
        time.sleep(0.2)
        (state / "stopped").write_text(expected_run)
    return ""


host_lane.run = run
host_lane.wait_for_incident = lambda *args, **kwargs: {{"state": "incident"}}


def experiment(lab, session, gate):
    established = drive.EstablishedRun(lab)
    host_lane.status = lambda ssm, instance, lab: {{"state": "none", "run_id": None}}

    def compare():
        host_lane.status = lambda ssm, instance, lab: {{"state": "incident", "run_id": "{run}"}}
        if {fail!r}:
            raise RuntimeError("compare failed")
        live = {{"first_arm": "skill", "lane_run_id": established(lab)}}
        return {{"id": "r-1", "status": "COMPLETE", "report": {{"live": live, "rows": []}}}}

    return drive.run_incident(
        None,
        "i-1",
        lab,
        compare,
        state,
        established=established,
        provenance={{}},
        verify=lambda report: ({{}}, []),
        gate=gate,
    )


drive.experiment = experiment
sys.argv = ["drive.py", "midweek"]
raise SystemExit(drive.main())
"""


@pytest.mark.parametrize("fail", [False, True], ids=["after-a-comparison", "after-a-failure"])
def test_the_driver_process_exits_143_after_a_sigterm_its_cleanup_deferred(tmp_path, fail):
    (tmp_path / "phase0").mkdir()
    (tmp_path / "discovery-ids.json").write_text(json.dumps({"ready": True}))
    script = DRIVER_SCRIPT.format(here=str(drive.HERE), state=str(tmp_path), run=NEW_RUN, fail=fail)
    environment = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run(  # noqa: S603 - fixed argv, no untrusted input
        [sys.executable, "-c", script],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert result.returncode == 128 + signal.SIGTERM, result.stderr
    assert (tmp_path / "stopped").read_text() == NEW_RUN
    assert ("RuntimeError: compare failed" in result.stderr) is fail
    assert ("SIGTERM arrived" in result.stderr) is fail


@pytest.mark.parametrize("state", ["started", "incident", "unknown"])
def test_nothing_starts_over_another_active_run(monkeypatch, tmp_path, clock, state):
    lane = FakeLane(monkeypatch, current=OLD_RUN, state=state)
    with pytest.raises(RuntimeError, match=f"is {state}"):
        incident(lane, tmp_path)
    assert lane.actions == [("status",)]


# --- drive: the second backend --------------------------------------------------------------


class FakeService:
    """``LiveComparisons`` as the driver uses it."""

    instances: list[FakeService] = []
    initialize_error: Exception | None = None
    becomes_ready = True
    log: list[str] | None = None

    def __init__(self, *, lane_runs):
        self.environment = {
            name: os.environ.get(name) for name in drive.backend_environment(OUTPUTS, "secret")
        }
        self.lane_runs = lane_runs
        self.ready = False
        self.closed = False
        self.started = []
        self.tasks = {}
        self.jobs = {}
        FakeService.instances.append(self)

    async def initialize(self):
        if FakeService.log is not None:
            FakeService.log.append("backend.initialize")
        if FakeService.initialize_error is not None:
            raise FakeService.initialize_error
        self.ready = FakeService.becomes_ready

    async def start(self, request, owner, client_id, token, refresh_token):
        self.started.append((request, owner, client_id, token, refresh_token))
        run_id = str(request.request_id)
        live = {"lane_run_id": self.lane_runs(request.scenario)}
        self.jobs[run_id] = {"id": run_id, "status": "COMPLETE", "report": {"live": live}}
        self.tasks[run_id] = asyncio.ensure_future(asyncio.sleep(0))

    async def close(self):
        self.closed = True


@pytest.fixture
def backend(monkeypatch):
    monkeypatch.setenv("MEE_CLUSTER_ARN", CLUSTER_ARN)
    monkeypatch.setenv("MEE_SOURCE_REVISION", "a" * 40)
    # `open_backend` writes these into the process environment. Setting each first makes
    # monkeypatch remember that it was absent, so the test's end removes what the code wrote; a
    # bare `delenv` of an absent name remembers nothing, and the values reached later tests.
    for name in drive.backend_environment(OUTPUTS, "secret"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setattr(FakeService, "instances", [])
    monkeypatch.setattr(FakeService, "initialize_error", None)
    monkeypatch.setattr(FakeService, "becomes_ready", True)
    monkeypatch.setattr(FakeService, "log", None)
    live = types.ModuleType("workshop_backend.live_comparison")
    live.__file__ = str(ROOT / "backend/workshop_backend/live_comparison.py")
    live.LiveComparisons = FakeService
    live.ComparisonRequest = types.SimpleNamespace
    auth = types.ModuleType("workshop_backend.agentcore_auth")
    auth.checked = []

    def access_subject(token, issuer, client_id):
        auth.checked.append((token, issuer, client_id))
        return SUBJECT

    auth.access_subject = access_subject
    monkeypatch.setitem(sys.modules, "workshop_backend.live_comparison", live)
    monkeypatch.setitem(sys.modules, "workshop_backend.agentcore_auth", auth)
    return auth


def opened(reviewer=None):
    """``open_backend`` for Midweek with the locked reviewer, run to its end."""
    reviewer = reviewer or drive.VerifiedReviewer()
    established = drive.EstablishedRun("midweek")
    return asyncio.run(drive.open_backend(OUTPUTS, "secret", established, reviewer))


def test_the_environment_is_set_before_the_backend_is_constructed(backend):
    established, reviewer = drive.EstablishedRun("midweek"), drive.VerifiedReviewer()
    service = asyncio.run(drive.open_backend(OUTPUTS, "secret", established, reviewer))
    assert service.environment == drive.backend_environment(OUTPUTS, "secret")
    assert service.lane_runs is established
    assert service.ready and not service.closed
    assert sys.modules["workshop_backend.live_comparison"].read_reviewer is reviewer


def test_a_reviewer_that_is_not_the_locked_one_is_refused_before_the_backend(backend, judged):
    root, _, _, reviewer = judged
    (root / drive.REVIEWER).write_text("GRADES = {'PASS'}\n")
    with pytest.raises(guards.TargetMismatch, match="restore it"):
        opened(reviewer)
    assert FakeService.instances == []
    assert not hasattr(sys.modules["workshop_backend.live_comparison"], "read_reviewer")


def test_a_backend_imported_from_outside_the_checkout_is_refused(backend):
    module = sys.modules["workshop_backend.live_comparison"]
    module.__file__ = "/elsewhere/backend/workshop_backend/live_comparison.py"
    with pytest.raises(guards.TargetMismatch, match="not from this checkout"):
        opened()
    assert FakeService.instances == []


def test_the_installed_backend_is_this_checkouts():
    drive.require_checkout_backend(importlib.import_module("workshop_backend.live_comparison"))


def test_the_backend_is_closed_after_a_failed_initialize(backend):
    FakeService.initialize_error = ValueError("AgentCore is not READY")
    with pytest.raises(ValueError, match="not READY"):
        opened()
    assert [service.closed for service in FakeService.instances] == [True]


def test_a_backend_that_is_not_ready_is_refused_and_closed(backend):
    FakeService.becomes_ready = False
    with pytest.raises(RuntimeError, match="not ready"):
        opened()
    assert [service.closed for service in FakeService.instances] == [True]


def test_the_comparison_runs_as_the_signed_in_participant(backend):
    service = FakeService(lane_runs=lambda lab: NEW_RUN)
    tokens = {"AccessToken": "access", "RefreshToken": "refresh"}
    job = asyncio.run(drive.compare(service, "friday", tokens, OUTPUTS))
    [(request, owner, client_id, token, refresh)] = service.started
    assert backend.checked == [("access", OUTPUTS["CognitoIssuer"], "client")]
    assert client_id == f"auth:cognito:{SUBJECT}"
    assert owner == "client:" + hashlib.sha256(f"auth:cognito:{SUBJECT}".encode()).hexdigest()
    assert (token, refresh) == ("access", "refresh")
    assert request.scenario == "friday" and request.pairs == 1
    assert request.skill == drive.SKILLS["friday"].read_text()
    assert job["id"] == str(request.request_id) and job["status"] == "COMPLETE"
    assert job["report"]["live"]["lane_run_id"] == NEW_RUN


class FakeCognito:
    def __init__(self, log, password_ok=True):
        self.log, self.password_ok = log, password_ok
        self.auth = []

    def describe_user_pool_client(self, UserPoolId, ClientId):
        self.log.append("cognito.describe_user_pool_client")
        return {"UserPoolClient": {"ClientSecret": "secret"}}

    def admin_initiate_auth(self, **arguments):
        self.log.append("cognito.admin_initiate_auth")
        self.auth.append(arguments)
        if not self.password_ok:
            error = {"Error": {"Code": "NotAuthorizedException", "Message": "bad"}}
            raise ClientError(error, "AdminInitiateAuth")
        return {"AuthenticationResult": {"AccessToken": "access", "RefreshToken": "refresh"}}


def test_sign_in_uses_the_admin_password_flow_with_the_secret_hash():
    cognito = FakeCognito([])
    participant = {"username": "mee-participant", "password": "pw"}
    tokens = drive.sign_in(cognito, OUTPUTS, "secret", participant)
    assert tokens["AccessToken"] == "access"
    [arguments] = cognito.auth
    assert arguments["UserPoolId"] == POOL and arguments["ClientId"] == "client"
    assert arguments["AuthFlow"] == "ADMIN_USER_PASSWORD_AUTH"
    assert arguments["AuthParameters"] == {
        "USERNAME": "mee-participant",
        "PASSWORD": "pw",
        "SECRET_HASH": drive.secret_hash("mee-participant", "client", "secret"),
    }


# --- drive: the order of checks, preparation and the incident -------------------------------


class FakeSession:
    region_name = "us-east-1"

    def __init__(self, log, cognito, ec2=None, control=None):
        self.log, self.cognito, self.ec2 = log, cognito, ec2 or FakeEc2()
        self.control = control or FakeControl(log)

    def client(self, name):
        self.log.append(f"client.{name}")
        if name == "sts":
            return types.SimpleNamespace(get_caller_identity=lambda: {"Account": ACCOUNT})
        if name == "ec2":
            return self.ec2
        if name == "rds":
            return FakeRds()
        if name == "cognito-idp":
            return self.cognito
        if name == "bedrock-agentcore-control":
            return self.control
        return f"{name}-client"


def fake_git(log, head=REVISION, status=""):
    """The driver's git runner for this checkout.

    It gives HEAD, the status of the source paths, no hidden files, and a file at HEAD as
    the checkout holds it.
    """

    def git(root, *arguments):
        assert root == drive.ROOT
        log.append(f"git {arguments[0]}")
        if arguments[0] == "show":
            revision, relative = arguments[1].split(":", 1)
            assert revision == head
            return (drive.ROOT / relative).read_text()
        return {"rev-parse": f"{head}\n", "status": status, "ls-files": ""}[arguments[0]]

    return git


#: What ``require_source`` asks git, in order, and its scan for extension modules.
SOURCE_CHECK = ["git rev-parse", "git status", "git ls-files", "extension scan"]


class Log(list):
    """The experiment's call log, which also carries its ``SignalGate``."""


@pytest.fixture
def experiment(monkeypatch, tmp_path, backend):
    """``experiment`` with every client faked and ``run_incident`` replaced by ``lane``.

    ``lane`` runs the comparison, then the ``verify`` the driver passed it, on a report that
    digests the Midweek skill and rubric as the backend does.
    """
    for name, value in SETTINGS.items():
        monkeypatch.setenv(name, value)
    monkeypatch.setattr(drive, "STATE", tmp_path)
    (tmp_path / "runtime-outputs.json").write_text(json.dumps(OUTPUTS))
    (tmp_path / "participant.json").write_text(json.dumps({"username": "u", "password": "p"}))
    (tmp_path / "discovery-ids.json").write_text(json.dumps(DISCOVERY))
    log = Log()
    monkeypatch.setattr(FakeService, "log", log)
    monkeypatch.setattr(drive, "git", fake_git(log))
    monkeypatch.setattr(drive, "extension_modules", lambda root: log.append("extension scan") or [])
    gate = drive.SignalGate()

    def lane(ssm, instance, lab, compare, folder, **options):
        log.append("lane")
        assert (ssm, instance, folder) == ("ssm-client", INSTANCE, tmp_path / "phase0")
        assert options["provenance"] == {
            "driver_revision": REVISION,
            "runtime_source_revision": REVISION,
        }
        assert options["gate"] is gate
        established = options["established"]
        assert established("midweek") is None
        established.run_id = NEW_RUN
        job = compare()
        report = {
            "skill_sha256": hashlib.sha256(drive.SKILLS[lab].read_text().encode()).hexdigest(),
            "rubric_sha256": hashlib.sha256(drive.RUBRICS[lab].read_text().encode()).hexdigest(),
        }
        findings, refusals = options["verify"](report)
        return {"lane_run_id": NEW_RUN, **findings, "refusals": refusals}, job

    monkeypatch.setattr(drive, "run_incident", lane)
    log.gate = gate
    return log


def run_experiment(log, session):
    return drive.experiment("midweek", session, log.gate)


def test_targets_participant_and_backend_are_ready_before_the_lane_is_touched(experiment):
    cognito = FakeCognito(experiment)
    summary, job = run_experiment(experiment, FakeSession(experiment, cognito))
    assert summary == {"lane_run_id": NEW_RUN, **CLEAN, "refusals": []}
    assert job["status"] == "COMPLETE"
    assert job["report"]["live"]["lane_run_id"] == NEW_RUN
    assert experiment == [
        *SOURCE_CHECK,
        "client.sts",
        "client.bedrock-agentcore-control",
        "control.get_agent_runtime",
        "control.get_evaluator",
        "control.get_online_evaluation_config",
        "client.ec2",
        "client.rds",
        "client.cognito-idp",
        "cognito.describe_user_pool_client",
        "cognito.admin_initiate_auth",
        "backend.initialize",
        *SOURCE_CHECK,
        "client.ssm",
        "lane",
        "cognito.admin_initiate_auth",
        *SOURCE_CHECK,
        "git show",
        "git show",
    ]
    [service] = FakeService.instances
    assert service.started and service.closed
    live = sys.modules["workshop_backend.live_comparison"]
    assert isinstance(live.read_reviewer, drive.VerifiedReviewer)


def test_a_checkout_changed_after_the_backend_opened_refuses_before_the_lane(
    experiment, monkeypatch
):
    statuses = iter(["", " M workshop/skill-study/review.py\n"])
    clean_git = fake_git(experiment)

    def git(root, *arguments):
        if arguments[0] == "status":
            experiment.append("git status")
            return next(statuses)
        return clean_git(root, *arguments)

    monkeypatch.setattr(drive, "git", git)
    with pytest.raises(guards.TargetMismatch, match="uncommitted or untracked"):
        run_experiment(experiment, FakeSession(experiment, FakeCognito(experiment)))
    assert experiment[-3:] == ["backend.initialize", "git rev-parse", "git status"]
    assert "client.ssm" not in experiment and "lane" not in experiment
    assert [service.closed for service in FakeService.instances] == [True]


def test_a_disabled_online_configuration_refuses_before_the_host_and_the_lane(experiment):
    control = FakeControl(experiment, config={"executionStatus": "DISABLED"})
    session = FakeSession(experiment, FakeCognito(experiment), control=control)
    with pytest.raises(guards.TargetMismatch, match="not ENABLED"):
        run_experiment(experiment, session)
    assert experiment[-1] == "control.get_online_evaluation_config"
    assert "client.ec2" not in experiment and "lane" not in experiment


def test_a_discovery_record_no_longer_ready_refuses_before_the_evaluation_reads(experiment):
    (drive.STATE / "discovery-ids.json").write_text(json.dumps({**DISCOVERY, "ready": False}))
    with pytest.raises(guards.TargetMismatch, match="ready"):
        run_experiment(experiment, FakeSession(experiment, FakeCognito(experiment)))
    assert experiment[-1] == "control.get_agent_runtime"


def test_a_bad_password_fails_before_the_backend_and_the_lane(experiment):
    with pytest.raises(ClientError, match="NotAuthorizedException"):
        run_experiment(experiment, FakeSession(experiment, FakeCognito(experiment, False)))
    assert "client.ssm" not in experiment and "lane" not in experiment
    assert FakeService.instances == []


def test_a_backend_that_is_not_ready_fails_before_the_lane(experiment):
    FakeService.becomes_ready = False
    with pytest.raises(RuntimeError, match="not ready"):
        run_experiment(experiment, FakeSession(experiment, FakeCognito(experiment)))
    assert "client.ssm" not in experiment and "lane" not in experiment
    assert [service.closed for service in FakeService.instances] == [True]


def test_a_missing_setting_fails_before_any_client(experiment, monkeypatch):
    monkeypatch.delenv("MEE_HOST_INSTANCE_ID")
    with pytest.raises(guards.TargetMismatch, match="MEE_HOST_INSTANCE_ID"):
        run_experiment(experiment, FakeSession(experiment, FakeCognito(experiment)))
    assert experiment == []


def test_a_wrong_lane_host_fails_before_any_cognito_call(experiment):
    session = FakeSession(experiment, FakeCognito(experiment), FakeEc2(vpc="vpc-elsewhere"))
    with pytest.raises(guards.TargetMismatch, match="Lane host VPC"):
        run_experiment(experiment, session)
    assert experiment == [
        *SOURCE_CHECK,
        "client.sts",
        "client.bedrock-agentcore-control",
        "control.get_agent_runtime",
        "control.get_evaluator",
        "control.get_online_evaluation_config",
        "client.ec2",
        "client.rds",
    ]


def test_a_checkout_at_another_revision_fails_before_any_client(experiment, monkeypatch):
    monkeypatch.setattr(drive, "git", fake_git(experiment, head="b" * 40))
    with pytest.raises(guards.TargetMismatch, match="MEE_SOURCE_REVISION"):
        run_experiment(experiment, FakeSession(experiment, FakeCognito(experiment)))
    assert experiment == ["git rev-parse"]


def test_a_dirty_checkout_fails_before_any_client(experiment, monkeypatch):
    dirty = fake_git(experiment, status=" M backend/workshop_backend/live_comparison.py\n")
    monkeypatch.setattr(drive, "git", dirty)
    with pytest.raises(guards.TargetMismatch, match="uncommitted or untracked"):
        run_experiment(experiment, FakeSession(experiment, FakeCognito(experiment)))
    assert experiment == ["git rev-parse", "git status"]


@pytest.mark.parametrize(
    "changes",
    [{"status": "UPDATING"}, {"environmentVariables": {"WORKSHOP_SOURCE_REVISION": "b" * 40}}],
)
def test_a_runtime_not_ready_at_the_revision_fails_before_the_host_and_the_lane(
    experiment, changes
):
    control = FakeControl(experiment, **changes)
    session = FakeSession(experiment, FakeCognito(experiment), control=control)
    with pytest.raises(guards.TargetMismatch):
        run_experiment(experiment, session)
    assert experiment[-1] == "control.get_agent_runtime"
    assert "client.ec2" not in experiment and "lane" not in experiment


# --- drive: the HALT and readiness gates in main -------------------------------------------


@pytest.fixture
def gated(monkeypatch, tmp_path):
    """``main`` with its state in ``tmp_path``; every later step is recorded, not run.

    The fake ``experiment`` also records the bytecode cache prefix it ran under and the
    handler SIGTERM had.
    """
    calls = []
    monkeypatch.setattr(drive, "STATE", tmp_path)
    monkeypatch.setattr(sys, "argv", ["drive.py", "midweek"])
    monkeypatch.setattr(sys, "pycache_prefix", sys.pycache_prefix)
    monkeypatch.setattr(drive.boto3, "Session", lambda: calls.append("session"))

    def experiment(lab, session, gate):
        prefix = sys.pycache_prefix
        calls.append(("experiment", lab))
        calls.append(("cache", prefix, prefix is not None and Path(prefix).is_dir()))
        calls.append(("gate", signal.getsignal(signal.SIGTERM) == gate.handle))
        return {"lane_run_id": NEW_RUN}, {"status": "COMPLETE"}

    monkeypatch.setattr(drive, "experiment", experiment)
    return calls


def write_discovery(folder, content):
    text = content if isinstance(content, str) else json.dumps(content)
    (folder / "discovery-ids.json").write_text(text)


def write_halt(folder, reason="message content reached aws/spans"):
    (folder / "phase0").mkdir()
    (folder / "phase0" / guards.HALT_NAME).write_text(json.dumps({"reason": reason}))


def test_main_runs_the_experiment_once_discovery_is_ready(gated, tmp_path, capsys):
    write_discovery(tmp_path, {"ready": True, "ready_at": "2026-10-03T12:00:00+00:00"})
    assert drive.main() == 0
    assert gated[:2] == ["session", ("experiment", "midweek")]
    assert NEW_RUN in capsys.readouterr().out


def test_main_imports_under_a_fresh_bytecode_cache_and_the_gate(gated, tmp_path):
    write_discovery(tmp_path, {"ready": True})
    original = sys.pycache_prefix
    drive.main()
    [(_, prefix, existed)] = [call for call in gated if call[0] == "cache"]
    assert existed and prefix != original
    assert Path(prefix).name.startswith("mee-drive-pycache-")
    assert Path(prefix).parent == Path(tempfile.gettempdir())
    assert not Path(prefix).exists()
    assert ("gate", True) in gated


def test_main_refuses_while_halt_exists_before_anything_else(gated, tmp_path, monkeypatch):
    write_halt(tmp_path)
    write_discovery(tmp_path, {"ready": True})
    monkeypatch.setattr(sys, "argv", ["drive.py", "not-a-lab"])
    with pytest.raises(guards.TargetMismatch, match="message content reached aws/spans"):
        drive.main()
    assert gated == []


def test_halt_is_checked_before_the_discovery_record(gated, tmp_path):
    write_halt(tmp_path)
    with pytest.raises(guards.TargetMismatch, match="HALT"):
        drive.main()
    assert gated == []


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (None, "does not exist"),
        ("{not json", "not readable JSON"),
        ("[]", "ready"),
        ({"ready": False, "evaluator_id": "e-1"}, "ready"),
        ({"evaluator_id": "e-1", "online_config_id": "c-1"}, "ready"),
        ({"ready": "true"}, "ready"),
        ({"ready": 1}, "ready"),
    ],
    ids=["missing", "malformed", "not-an-object", "false", "absent", "string", "one"],
)
def test_main_refuses_until_discovery_records_ready_true(gated, tmp_path, content, message):
    if content is not None:
        write_discovery(tmp_path, content)
    with pytest.raises(guards.TargetMismatch, match=message) as raised:
        drive.main()
    assert "deploy.py discovery" in str(raised.value)
    assert gated == []


# --- drive: the signal gate ----------------------------------------------------------------


@pytest.mark.parametrize("number", [signal.SIGTERM, signal.SIGHUP])
def test_a_first_signal_raises_and_a_later_one_is_held(number):
    before = {each: signal.getsignal(each) for each in drive.GATED_SIGNALS}
    held = []
    with pytest.raises(SystemExit) as raised, drive.SignalGate() as gate:
        try:
            os.kill(os.getpid(), number)
            time.sleep(5)
        finally:
            os.kill(os.getpid(), signal.SIGTERM)
            time.sleep(0.01)
            held.append((gate.deferring, gate.received))
    assert raised.value.code == 128 + number
    assert held == [(True, number)]
    assert {each: signal.getsignal(each) for each in drive.GATED_SIGNALS} == before


def test_a_signal_held_while_nothing_fails_exits_after_the_block():
    finished = []
    with pytest.raises(SystemExit) as raised, drive.SignalGate() as gate:
        gate.deferring = True
        os.kill(os.getpid(), signal.SIGHUP)
        time.sleep(0.01)
        finished.append(True)
    assert finished == [True] and raised.value.code == 128 + signal.SIGHUP
    assert raised.value.__cause__ is None


def test_no_signal_leaves_the_block_as_it_was():
    with pytest.raises(ValueError, match="plain"), drive.SignalGate():
        raise ValueError("plain")
    with drive.SignalGate() as gate:
        pass
    assert gate.received is None


def test_an_inherited_ignore_is_kept_while_the_driver_runs():
    previous = signal.signal(signal.SIGHUP, signal.SIG_IGN)
    try:
        with drive.SignalGate() as gate:
            inside = signal.getsignal(signal.SIGHUP)
            os.kill(os.getpid(), signal.SIGHUP)
            time.sleep(0.01)
        after = signal.getsignal(signal.SIGHUP)
    finally:
        signal.signal(signal.SIGHUP, previous)
    assert inside is signal.SIG_IGN and after is signal.SIG_IGN
    assert gate.received is None
